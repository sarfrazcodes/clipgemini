from typing import Literal
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationError
from app.models.media_asset import MediaAsset
from app.models.music_analysis import MusicAnalysis
from app.models.transcription import TranscriptionStatus
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.rendering.validator import RenderValidator
from app.schemas.asset_request import StudioAssetRequestCreate
from app.schemas.auto_edit import AutoEditAudioSettings, AutoEditRequest, AutoEditResponse
from app.schemas.render_job import RenderJobCreateRequest
from app.services import analysis_service, asset_request_service, render_job_service
from app.services.ai.auto_edit_director import AutoEditDirector
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.storage.base import StorageProvider
from app.services.transcription_service import get_latest_transcription


class AutoCreateReelRequest(BaseModel):
    asset_id: str
    prompt: str = Field(
        default="Find the most exciting moments and make a cinematic 30-second reel.",
        min_length=3,
        max_length=4000,
    )
    target_duration_seconds: float = Field(default=30.0, ge=3.0, le=180.0)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] = "9:16"
    editing_style: str = "cinematic"
    caption_style: Literal["off", "classic", "bold", "karaoke", "minimal", "pop"] = "bold"
    caption_script: Literal["auto", "original", "roman"] = "auto"
    auto_render: bool = False


class AutoReelService:
    """
    One-click workflow for turning a single ~3-minute video into a curated 30s reel:
    - Adaptive frame sampling (up to 36 frames) + VideoAnalysis reuse
    - Local audio/beat analysis + cached transcript reuse
    - Optional StudioAssetRequest for a clean separate soundtrack
    - Beat-synced AutoEditDirector plan + optional RenderJob
    """

    def __init__(
        self,
        music_service: MusicAnalysisService | None = None,
        auto_edit_director: AutoEditDirector | None = None,
    ) -> None:
        self.music_service = music_service or MusicAnalysisService()
        self.auto_edit_director = auto_edit_director or AutoEditDirector()

    def auto_create_reel(
        self,
        *,
        db: Session,
        project_id: str,
        request: AutoCreateReelRequest,
        storage: StorageProvider,
    ) -> AutoEditResponse:
        settings = get_settings()
        asset = db.scalar(
            select(MediaAsset).where(
                MediaAsset.id == request.asset_id,
                MediaAsset.project_id == project_id,
            )
        )
        if asset is None:
            raise NotFoundError("Source video asset not found in project.")
        if not asset.content_type.startswith("video/"):
            raise ValidationError("Auto Create Reel requires a video asset.")

        notices: list[str] = []

        # 1. Visual understanding (reuse cached VideoAnalysis or run adaptive sampling up to 36 frames)
        existing_va = db.scalar(
            select(VideoAnalysis)
            .where(
                VideoAnalysis.asset_id == asset.id,
                VideoAnalysis.status == AnalysisStatus.COMPLETED.value,
            )
            .order_by(VideoAnalysis.created_at.desc())
            .limit(1)
        )
        if existing_va is None:
            orig_max_frames = settings.ANALYSIS_MAX_FRAMES
            dur = float(asset.duration_seconds or 30.0)
            adaptive_frames = min(
                settings.AUTO_REEL_MAX_FRAMES,
                max(12, int(round(dur / 5.0))),
            )
            try:
                from sqlalchemy.orm import sessionmaker
                from app.services.ai.gemini_vision import GeminiVisionAnalyzer
                from app.services.video.frame_extractor import FrameExtractionService
                from app.services.video.scene_detector import VideoSceneDetector
                from app.models.video_analysis import AnalysisStage

                settings.ANALYSIS_MAX_FRAMES = adaptive_frames
                fp = analysis_service.compute_content_fingerprint(asset)
                rec = VideoAnalysis(
                    asset_id=asset.id,
                    status=AnalysisStatus.PENDING.value,
                    stage=AnalysisStage.QUEUED.value,
                    progress_percent=0,
                    content_fingerprint=fp,
                    analysis_version=1,
                )
                db.add(rec)
                db.commit()
                db.refresh(rec)
                temp_sf = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
                analysis_service.execute_analysis_job(
                    rec.id,
                    temp_sf,
                    storage,
                    VideoSceneDetector(),
                    FrameExtractionService(),
                    GeminiVisionAnalyzer(),
                )
            finally:
                settings.ANALYSIS_MAX_FRAMES = orig_max_frames

        # 2. Local audio / beat analysis if audio stream exists
        soundtrack_id: str | None = None
        if asset.audio_codec:
            try:
                ma: MusicAnalysis = self.music_service.analyze_asset(db, asset, storage)
                if ma.is_reliable:
                    soundtrack_id = asset.id
            except Exception:
                pass

            tr = get_latest_transcription(db, asset.id)
            if tr and tr.status == TranscriptionStatus.COMPLETED.value and soundtrack_id is None:
                # Speech present without clean separate music -> surface optional soundtrack request
                asset_request_service.create_asset_request(
                    db,
                    project_id,
                    StudioAssetRequestCreate(
                        requested_media_type="audio",
                        requested_asset_role="soundtrack",
                        title="Optional Background Soundtrack",
                        reason="Your video contains spoken dialogue; adding a separate soundtrack improves pacing.",
                        required_or_optional="optional",
                        accepted_formats=["MP3", "WAV", "AAC", "M4A"],
                    ),
                )
                notices.append(
                    "Created an optional StudioAssetRequest for a separate background soundtrack."
                )

        # 3. Generate curated Auto Edit plan
        auto_req = AutoEditRequest(
            prompt=request.prompt,
            video_asset_ids=[asset.id],
            soundtrack_asset_id=None,  # keep source audio directly from video clips
            target_duration_seconds=request.target_duration_seconds,
            aspect_ratio=request.aspect_ratio,
            editing_style=request.editing_style,
            transition_intensity="balanced",
            beat_sync_enabled=bool(soundtrack_id),
            beat_sync_strength="balanced",
            caption_style=request.caption_style,
            caption_script=request.caption_script,
            audio=AutoEditAudioSettings(
                background_music_volume=0.0,
                original_audio_volume=1.0,
                mute_original_audio=False,
                preserve_speech=True,
                duck_under_speech=False,
            ),
            auto_render=False,
        )
        res = self.auto_edit_director.generate_auto_edit_plan(
            db=db,
            project_id=project_id,
            request=auto_req,
            storage=storage,
        )
        res.notices.extend(notices)

        if request.auto_render and res.plan.plan is not None:
            job = render_job_service.create_render_job(
                db,
                res.plan.id,
                storage,
                RenderValidator(),
                options=RenderJobCreateRequest(
                    captions_enabled=bool(res.plan.plan.captions)
                    and request.caption_style != "off"
                ),
            )
            res.render_job_id = job.id
        return res
