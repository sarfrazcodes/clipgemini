import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models.media_asset import MediaAsset
from app.models.reference_style import ReferenceStyleProfile
from app.schemas.media_asset import MediaAssetRead
from app.schemas.reference_style import (
    ReferenceAudioPacingProfile,
    ReferenceReelStatusResponse,
    ReferenceStyleProfilePayload,
    ReferenceStyleProfileRead,
)
from app.services import asset_service
from app.services.ai.structured_output import run_gemini_structured_with_recovery
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageProvider
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer
from app.services.video.frame_extractor import FrameExtractionService
from app.services.video.scene_detector import VideoSceneDetector

logger = get_logger(__name__)


def _reference_fingerprint(asset: MediaAsset) -> str:
    payload = f"{asset.id}:{asset.file_size_bytes}:{asset.duration_seconds}:{asset.storage_key}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ReferenceReelAnalyzer:
    """
    Analyses an uploaded reference reel purely as an editing-style guide.
    Never copies reference pixels or copyrighted audio into final source timelines.
    """

    def __init__(
        self,
        scene_detector: VideoSceneDetector | None = None,
        frame_extractor: FrameExtractionService | None = None,
        music_service: MusicAnalysisService | None = None,
    ) -> None:
        self.scene_detector = scene_detector or VideoSceneDetector()
        self.frame_extractor = frame_extractor or FrameExtractionService()
        self.music_service = music_service or MusicAnalysisService()

    def get_reference_status(
        self, db: Session, project_id: str
    ) -> ReferenceReelStatusResponse:
        get_project_or_404(db, project_id)
        ref_asset = db.scalar(
            select(MediaAsset)
            .where(
                MediaAsset.project_id == project_id,
                MediaAsset.asset_role == "reference_reel",
            )
            .order_by(MediaAsset.created_at.desc())
            .limit(1)
        )
        profile = db.scalar(
            select(ReferenceStyleProfile).where(
                ReferenceStyleProfile.project_id == project_id
            )
        )
        return ReferenceReelStatusResponse(
            project_id=project_id,
            reference_asset=(
                MediaAssetRead.model_validate(ref_asset).model_dump(mode="json")
                if ref_asset
                else None
            ),
            style_profile=(
                ReferenceStyleProfileRead(
                    id=profile.id,
                    project_id=profile.project_id,
                    asset_id=profile.asset_id,
                    content_fingerprint=profile.content_fingerprint,
                    status=profile.status,
                    profile_json=profile.profile_json,
                    human_summary=profile.human_summary,
                    error_message=profile.error_message,
                    created_at=profile.created_at,
                    updated_at=profile.updated_at,
                )
                if profile
                else None
            ),
        )

    async def upload_or_replace_reference(
        self,
        *,
        db: Session,
        project_id: str,
        upload_file: UploadFile,
        storage: StorageProvider,
    ) -> ReferenceReelStatusResponse:
        get_project_or_404(db, project_id)
        existing_refs = list(
            db.scalars(
                select(MediaAsset).where(
                    MediaAsset.project_id == project_id,
                    MediaAsset.asset_role == "reference_reel",
                )
            ).all()
        )
        new_asset = await asset_service.upload_project_video(
            db=db,
            project_id=project_id,
            upload_file=upload_file,
            storage=storage,
            analyzer=FFmpegVideoAnalyzer(),
            asset_role="reference_reel",
        )
        # Clean up previous reference reel assets & invalidate stale cached profile
        for old in existing_refs:
            if old.id != new_asset.id:
                asset_service.delete_asset(db, old.id, storage)
        existing_prof = db.scalar(
            select(ReferenceStyleProfile).where(
                ReferenceStyleProfile.project_id == project_id
            )
        )
        if existing_prof is not None:
            existing_prof.asset_id = new_asset.id
            existing_prof.status = "pending"
            existing_prof.content_fingerprint = ""
            existing_prof.profile_json = {}
            existing_prof.human_summary = ""
            existing_prof.error_message = None
            db.commit()
        return self.get_reference_status(db, project_id)

    def remove_reference(
        self, *, db: Session, project_id: str, storage: StorageProvider
    ) -> None:
        get_project_or_404(db, project_id)
        refs = list(
            db.scalars(
                select(MediaAsset).where(
                    MediaAsset.project_id == project_id,
                    MediaAsset.asset_role == "reference_reel",
                )
            ).all()
        )
        for asset in refs:
            asset_service.delete_asset(db, asset.id, storage)
        prof = db.scalar(
            select(ReferenceStyleProfile).where(
                ReferenceStyleProfile.project_id == project_id
            )
        )
        if prof is not None:
            db.delete(prof)
            db.commit()

    def analyze_reference(
        self,
        *,
        db: Session,
        project_id: str,
        storage: StorageProvider,
        force: bool = False,
    ) -> ReferenceReelStatusResponse:
        get_project_or_404(db, project_id)
        ref_asset = db.scalar(
            select(MediaAsset)
            .where(
                MediaAsset.project_id == project_id,
                MediaAsset.asset_role == "reference_reel",
            )
            .order_by(MediaAsset.created_at.desc())
            .limit(1)
        )
        if ref_asset is None:
            raise NotFoundError(
                "No reference reel uploaded for this project. Upload one first."
            )

        fp = _reference_fingerprint(ref_asset)
        prof = db.scalar(
            select(ReferenceStyleProfile).where(
                ReferenceStyleProfile.project_id == project_id
            )
        )
        if (
            not force
            and prof is not None
            and prof.status == "completed"
            and prof.content_fingerprint == fp
            and prof.profile_json
        ):
            return self.get_reference_status(db, project_id)

        if prof is None:
            prof = ReferenceStyleProfile(
                project_id=project_id,
                asset_id=ref_asset.id,
                content_fingerprint=fp,
                status="processing",
            )
            db.add(prof)
            db.commit()
            db.refresh(prof)
        else:
            prof.asset_id = ref_asset.id
            prof.content_fingerprint = fp
            prof.status = "processing"
            prof.error_message = None
            db.commit()

        settings = get_settings()
        video_path = storage.get_file_path(ref_asset.storage_key)
        duration = float(ref_asset.duration_seconds or 15.0)

        # 1. Deterministic shot boundary + frame extraction + local audio pacing
        scenes = self.scene_detector.detect_scenes(video_path, duration)
        frames: list[Any] = []
        try:
            frames = self.frame_extractor.extract_frames(
                video_path=video_path,
                project_id=project_id,
                asset_id=ref_asset.id,
                duration_seconds=duration,
                scenes=scenes,
                storage=storage,
            )

            bpm: float | None = None
            beat_drops: list[float] = []
            if ref_asset.audio_codec:
                try:
                    ma = self.music_service.analyze_asset(db, ref_asset, storage)
                    if ma.is_reliable and ma.estimated_bpm:
                        bpm = float(ma.estimated_bpm)
                    beat_drops = [float(x) for x in (ma.downbeat_candidates or [])[:6]]
                except Exception as exc:
                    logger.warning("Reference audio pacing skipped: %s", exc)

            # 2. Gemini structured visual/editing analysis on extracted frames
            payload = self._call_gemini_reference_analyzer(
                settings=settings,
                ref_asset=ref_asset,
                duration=duration,
                scenes=scenes,
                frames=frames,
                bpm=bpm,
                beat_drops=beat_drops,
            )
            payload.representative_frame_timestamps = [
                round(float(f.timestamp_sec), 2) for f in frames[:12]
            ]

            prof.status = "completed"
            prof.profile_json = payload.model_dump(mode="json")
            prof.human_summary = payload.human_readable_summary
            prof.error_message = None
            db.commit()
            return self.get_reference_status(db, project_id)
        except Exception as exc:
            prof.status = "failed"
            prof.error_message = str(exc)
            db.commit()
            if isinstance(exc, AppException):
                raise
            raise AppException(
                f"Reference reel analysis failed: {exc}",
                status_code=502,
                error_code="reference_analysis_failed",
            ) from exc
        finally:
            self.frame_extractor.cleanup_frames(frames)

    def _call_gemini_reference_analyzer(
        self,
        *,
        settings: Any,
        ref_asset: MediaAsset,
        duration: float,
        scenes: list[Any],
        frames: list[Any],
        bpm: float | None,
        beat_drops: list[float],
    ) -> ReferenceStyleProfilePayload:
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is required to analyze the reference reel.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        scene_lines = [
            f"Scene {i+1}: {s.start_time:.2f}s - {s.end_time:.2f}s ({max(0.1, s.end_time - s.start_time):.2f}s)"
            for i, s in enumerate(scenes[:30])
        ]
        avg_cut = round(duration / max(1, len(scenes)), 2)
        cuts_per_min = round((max(1, len(scenes)) / max(1.0, duration)) * 60.0, 1)

        prompt_text = (
            "You are a senior short-form video editor analyzing a REFERENCE REEL strictly to understand "
            "its editing techniques, visual pacing, typography hierarchy, transitions, and camera motion.\n"
            "Do NOT transcribe copyrighted brand names as required output text; generalize the techniques.\n\n"
            f"Reference Metadata: duration={duration:.2f}s, resolution={ref_asset.width}x{ref_asset.height}, "
            f"detected_scenes={len(scenes)}, approx_avg_shot={avg_cut}s (~{cuts_per_min} cuts/min), "
            f"detected_bpm={bpm}, candidate_drops={beat_drops}.\n"
            "Detected visual cuts:\n" + ("\n".join(scene_lines) or "Single continuous take") + "\n\n"
            "Inspect the chronological frames below (each precedes its timestamp) and return ONLY structured JSON "
            "matching ReferenceStyleProfilePayload:\n"
            "- editing_rhythm: pacing, fast vs slow sections, hook duration, buildup/payoff, ending.\n"
            "- camera_movement: zoom-in/out, push-in, pan, handheld shake, static ratio, speed ramps.\n"
            "- transition_distribution: counts of observed cuts/transitions (do NOT label normal cuts as complex effects).\n"
            "- typography: font style, weight, placement, colors, background, word highlights, small_labels vs medium_explanatory vs large_headlines.\n"
            "- visual_design: color palette, contrast, brightness, saturation, composition, overlays, aspect_ratio.\n"
            "- audio_pacing: music intensity, beat driven cuts, dialogue presence, silence pauses.\n"
            "- shots: shot-by-shot breakdown within [0, duration].\n"
            "- human_readable_summary: 3-5 concise bullet sentences summarizing what ClipGemini learned from this reference."
        )

        contents: list[Any] = [prompt_text]
        for frame in frames[:20]:
            p = Path(frame.file_path)
            if p.is_file():
                contents.append(f"[Reference Frame @ {frame.timestamp_sec:.2f}s]")
                contents.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="image/jpeg"))

        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        try:
            parsed, _ = run_gemini_structured_with_recovery(
                client=client,
                model_name=settings.GEMINI_MODEL,
                contents=contents,
                response_model=ReferenceStyleProfilePayload,
                temperature=0.2,
                error_code="invalid_reference_profile",
                error_prefix="Reference analyzer returned invalid structured output",
                max_attempts=2,
            )
            return parsed
        except AppException as exc:
            if exc.error_code == "gemini_api_error":
                raise
            logger.warning("Reference JSON validation fallback triggered: %s", exc.message)
            return ReferenceStyleProfilePayload(
                audio_pacing=ReferenceAudioPacingProfile(
                    estimated_bpm=bpm,
                    beat_drop_timestamps=beat_drops,
                    beat_driven_cuts=bpm is not None,
                ),
                confidence=0.45,
                human_readable_summary=(
                    f"Analyzed {len(scenes)} visual cuts across {duration:.1f}s "
                    f"(avg {avg_cut:.1f}s/shot, ~{cuts_per_min} cuts/min)."
                ),
            )
