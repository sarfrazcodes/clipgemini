import json
from typing import Any, Literal
import uuid

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models.editing_plan import (
    EditingPlan,
    PlanGenerationStage,
    PlanGenerationStatus,
)
from app.models.media_asset import MediaAsset
from app.models.music_analysis import MusicAnalysis
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.schemas.editing_plan import (
    ALLOWED_MOTION_EFFECTS,
    ALLOWED_TRANSITION_TYPES,
    OUTPUT_PROFILES,
    AudioEnvelopeSpec,
    AudioTrackSpec,
    CaptionItemSpec,
    CaptionWordTiming,
    ClipTransitionSpec,
    EditingPlanDocument,
    EditingPlanRead,
    EditingRecommendations,
    MotionEffectType,
    MotionSpec,
    SubtitleStyleSpec,
    TimelineClipSpec,
    TransitionType,
    VoiceoverTrackSpec,
)
from app.schemas.viral_reel import ViralReelRequest, ViralReelResponse
from app.services.ai.brand_asset_analyzer import BrandAssetAnalyzer
from app.services.ai.project_context_builder import (
    ProjectContextBuilder,
    ProjectContextSnapshot,
)
from app.services.audio.beat_sync_service import BeatSynchronizationService
from app.services.audio.dialogue_analysis_service import (
    DialogueAnalysisResult,
    DialogueAnalysisService,
)
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.audio.music_structure_service import (
    MusicStructureService,
    MusicStructureSummary,
)
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageProvider
from app.services.transcription.subtitle_service import SubtitleSyncService
from app.services.video.candidate_segments import CandidateSegmentService

logger = get_logger(__name__)


class _GeminiViralClipDecision(BaseModel):
    asset_id: str = Field(description="Exact existing asset_id from the project.")
    source_start_sec: float = Field(default=0.0, ge=0.0)
    source_end_sec: float = Field(default=3.0, ge=0.2)
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    motion_effect: Literal[
        "static_hold",
        "zoom_in",
        "zoom_out",
        "pan_left",
        "pan_right",
        "ken_burns",
        "zoom_punch",
    ] = "zoom_in"
    transition_type: Literal[
        "cut",
        "cross_dissolve",
        "fade_through_black",
        "wipe_left",
        "flash_white",
        "flash_black",
    ] = "cut"
    transition_duration_seconds: float = Field(default=0.0, ge=0.0, le=1.2)
    selection_reason: str = ""


class _GeminiViralReelPlan(BaseModel):
    narrative_structure: Literal[
        "dialogue_first",
        "music_buildup",
        "pure_music",
        "cinematic_story",
    ] = "dialogue_first"
    plan_summary: str = Field(min_length=1)
    storytelling_approach: str = Field(min_length=1)
    opening_strategy: str = ""
    ending_strategy: str = ""
    music_intro_volume: float = Field(default=0.08, ge=0.0, le=0.5)
    clips: list[_GeminiViralClipDecision] = Field(min_length=1)


class ViralReelDirector:
    """
    Dialogue-driven, music-synchronized Viral Reel Director.
    Reuses ProjectContextBuilder, DialogueAnalysisService, MusicAnalysisService,
    MusicStructureService, BrandAssetAnalyzer, BeatSynchronizationService, and EditingPlanDocument.
    """

    def __init__(
        self,
        dialogue_service: DialogueAnalysisService | None = None,
        music_service: MusicAnalysisService | None = None,
        structure_service: MusicStructureService | None = None,
        beat_sync_service: BeatSynchronizationService | None = None,
        image_analyzer: BrandAssetAnalyzer | None = None,
        candidate_service: CandidateSegmentService | None = None,
    ) -> None:
        self.dialogue_service = dialogue_service or DialogueAnalysisService()
        self.music_service = music_service or MusicAnalysisService()
        self.structure_service = structure_service or MusicStructureService()
        self.beat_sync_service = beat_sync_service or BeatSynchronizationService()
        self.image_analyzer = image_analyzer or BrandAssetAnalyzer()
        self.candidate_service = candidate_service or CandidateSegmentService()

    def generate_viral_reel(
        self,
        *,
        db: Session,
        project_id: str,
        request: ViralReelRequest,
        storage: StorageProvider,
    ) -> ViralReelResponse:
        project = get_project_or_404(db, project_id)
        notices: list[str] = []

        all_assets = list(
            db.scalars(
                select(MediaAsset)
                .where(MediaAsset.project_id == project_id)
                .order_by(MediaAsset.created_at.asc())
            ).all()
        )
        assets_by_id = {a.id: a for a in all_assets}
        visual_assets = [
            a
            for a in all_assets
            if a.content_type.startswith("image/") or a.content_type.startswith("video/")
        ]
        if not visual_assets:
            raise ValidationError(
                "Upload at least one video or image before generating a Viral Reel."
            )

        context_snapshot = ProjectContextBuilder().build_context(db, project_id)

        # 1. Dialogue Intelligence (reusing cached ElevenLabs Scribe transcripts)
        dialogue_asset: MediaAsset | None = None
        dialogue_info: DialogueAnalysisResult | None = None
        if request.dialogue_asset_id:
            dialogue_asset = assets_by_id.get(request.dialogue_asset_id)
            if dialogue_asset is None:
                raise NotFoundError("Selected dialogue asset not found in project.")
            dialogue_info = self.dialogue_service.analyze_asset_dialogue(db, dialogue_asset)
        else:
            # Auto-detect asset assigned 'dialogue' or 'narration' role if present
            auto_diag = next(
                (a for a in all_assets if a.asset_role in ("dialogue", "narration")),
                None,
            )
            if auto_diag is not None:
                dialogue_asset = auto_diag
                dialogue_info = self.dialogue_service.analyze_asset_dialogue(db, auto_diag)

        # 2. Music Intelligence + Build-up / Drop Detection
        soundtrack_asset: MediaAsset | None = None
        music_analysis: MusicAnalysis | None = None
        music_structure: MusicStructureSummary | None = None
        if request.soundtrack_asset_id:
            soundtrack_asset = assets_by_id.get(request.soundtrack_asset_id)
            if soundtrack_asset is None:
                raise NotFoundError("Selected soundtrack asset not found in project.")
            music_analysis = self.music_service.analyze_asset(db, soundtrack_asset, storage)
            music_structure = self.structure_service.analyze_structure(music_analysis)
            if not music_analysis.is_reliable:
                notices.append(
                    "Soundtrack beat confidence is low; pacing will not force inaccurate beat cuts."
                )

        # 3. Reuse VideoAnalysis & cached image insights
        video_analyses_pairs: list[tuple[MediaAsset, VideoAnalysis]] = []
        for a in visual_assets:
            if not a.content_type.startswith("video/"):
                continue
            va = db.scalar(
                select(VideoAnalysis)
                .where(
                    VideoAnalysis.asset_id == a.id,
                    VideoAnalysis.status == AnalysisStatus.COMPLETED.value,
                )
                .order_by(VideoAnalysis.created_at.desc())
                .limit(1)
            )
            if va is not None:
                video_analyses_pairs.append((a, va))

        candidates = self.candidate_service.build_candidates(video_analyses_pairs)
        image_insights = self.image_analyzer.analyze_image_assets(
            db=db,
            project_id=project_id,
            assets=visual_assets,
            storage=storage,
            product_context=request.prompt,
        )

        # 4. Call Gemini Viral Reel Director
        ai_plan = self._call_gemini_viral_director(
            request=request,
            context_snapshot=context_snapshot,
            visual_assets=visual_assets,
            candidates=candidates,
            image_insights=image_insights,
            dialogue_info=dialogue_info,
            music_analysis=music_analysis,
            music_structure=music_structure,
        )

        # 5. Validate every clip decision strictly server-side
        raw_clips: list[TimelineClipSpec] = []
        for idx, dec in enumerate(ai_plan.clips):
            asset = assets_by_id.get(dec.asset_id)
            if asset is None:
                raise ValidationError(
                    f"Viral Reel Director referenced unknown asset_id '{dec.asset_id}'."
                )
            if asset.content_type.startswith("audio/"):
                raise ValidationError(
                    f"Audio asset '{asset.original_filename}' cannot be placed on V1 video track."
                )

            is_image = asset.content_type.startswith("image/")
            max_dur = 12.0 if is_image else float(asset.duration_seconds or dec.source_end_sec or 4.0)
            if is_image:
                s_start = 0.0
                s_end = round(max(0.8, min(dec.source_end_sec - dec.source_start_sec or 2.0, 8.0)), 3)
            else:
                s_start = round(max(0.0, min(dec.source_start_sec, max(0.0, max_dur - 0.5))), 3)
                s_end = round(min(max_dur, max(s_start + 0.5, dec.source_end_sec)), 3)

            trans_type: TransitionType = (
                dec.transition_type
                if dec.transition_type in ALLOWED_TRANSITION_TYPES
                else "cut"
            )
            if request.reduced_flashing and trans_type in ("flash_white", "flash_black"):
                trans_type = "cross_dissolve"

            trans_dur = dec.transition_duration_seconds
            if trans_type in ("flash_white", "flash_black"):
                trans_dur = round(max(0.12, min(0.24, trans_dur or 0.18)), 3)
            elif trans_type == "cut":
                trans_dur = 0.0
            else:
                trans_dur = round(max(0.15, min(1.0, trans_dur or 0.35)), 3)

            motion_eff: MotionEffectType = (
                dec.motion_effect
                if dec.motion_effect in ALLOWED_MOTION_EFFECTS
                else "zoom_in"
            )
            speed = round(max(0.5, min(2.0, dec.playback_speed)), 2)

            raw_clips.append(
                TimelineClipSpec(
                    id=str(uuid.uuid4()),
                    sequence_index=idx,
                    asset_id=asset.id,
                    original_filename=asset.original_filename,
                    item_type="image" if is_image else "video",
                    track_type="V1",
                    source_start_sec=s_start,
                    source_end_sec=s_end,
                    playback_speed=speed,
                    selection_reason=dec.selection_reason or ai_plan.narrative_structure,
                    transition_after="cut",
                    transition=ClipTransitionSpec(
                        type=trans_type,
                        duration_seconds=trans_dur,
                        transition_alignment="beat" if request.beat_sync_enabled else "center",
                        enabled=trans_type != "cut" and trans_dur > 0,
                    ),
                    volume=0.0 if request.mute_original_audio else request.original_audio_volume,
                    muted=request.mute_original_audio,
                    enabled=True,
                    motion=MotionSpec(effect=motion_eff, intensity=0.5),
                )
            )

        asset_durations = {
            a.id: (12.0 if a.content_type.startswith("image/") else float(a.duration_seconds or 10.0))
            for a in visual_assets
        }
        trans_intensity_mapped = (
            "minimal"
            if request.transition_intensity == "subtle"
            else ("dynamic" if request.transition_intensity == "dramatic" else "balanced")
        )
        sync_result = self.beat_sync_service.synchronize(
            clips=raw_clips,
            asset_durations=asset_durations,
            music_analysis=music_analysis,
            target_duration_seconds=request.target_duration_seconds,
            enabled=request.beat_sync_enabled,
            strength=request.beat_sync_strength,
            editing_style=request.editing_style,
            transition_intensity=trans_intensity_mapped,
        )

        # 6. Dynamic Audio Envelope (dialogue opening -> build-up -> drop)
        diag_end = (
            dialogue_info.dialogue_end_sec
            if dialogue_info and dialogue_info.has_dialogue
            else 0.0
        )
        drop_sec = request.manual_drop_sec
        if drop_sec is None and music_structure and music_structure.best_drop_sec:
            drop_sec = music_structure.best_drop_sec
        if drop_sec is None:
            drop_sec = round(max(diag_end + 1.5, sync_result.estimated_duration_seconds * 0.35), 2)

        buildup_start = round(max(diag_end, drop_sec - 2.0), 2)
        envelope = (
            AudioEnvelopeSpec(
                enabled=bool(diag_end > 0 or ai_plan.narrative_structure in ("dialogue_first", "music_buildup")),
                dialogue_end_sec=round(diag_end, 3),
                music_intro_volume=round(ai_plan.music_intro_volume, 2),
                buildup_start_sec=buildup_start,
                drop_sec=round(drop_sec, 3),
                music_target_volume=request.background_music_volume,
            )
            if soundtrack_asset is not None
            else None
        )

        # 7. Captions aligned to Dialogue words (Original / Roman Hindi)
        captions: list[CaptionItemSpec] = []
        captions_enabled = request.caption_style != "off"
        sub_style_id = request.caption_style if request.caption_style != "off" else "bold"
        if captions_enabled and dialogue_info and dialogue_info.has_dialogue and dialogue_info.words:
            sub_service = SubtitleSyncService()
            use_roman = request.caption_script == "roman" and bool(dialogue_info.romanized_words)
            selected_words = dialogue_info.romanized_words if use_roman else dialogue_info.words
            cues = sub_service.group_words_into_cues(
                selected_words,
                max_end_time=sync_result.estimated_duration_seconds,
            )
            for c_idx, cue in enumerate(cues):
                captions.append(
                    CaptionItemSpec(
                        caption_id=f"viral_cap_{c_idx}",
                        text=cue.text,
                        original_text=cue.text if not use_roman else None,
                        romanized_text=cue.text if use_roman else None,
                        start_time=cue.start,
                        end_time=cue.end,
                        style_id=sub_style_id,
                        position="bottom",
                        words=[
                            CaptionWordTiming(
                                text=w.text,
                                start=w.start,
                                end=w.end,
                            )
                            for w in selected_words
                            if w.start >= cue.start - 0.01 and w.end <= cue.end + 0.01
                        ],
                    )
                )

        # 8. Persist new immutable EditingPlan revision
        width, height = OUTPUT_PROFILES.get(request.aspect_ratio, (1080, 1920))
        existing_plans = list(
            db.scalars(select(EditingPlan).where(EditingPlan.project_id == project.id)).all()
        )
        next_version = max([p.version for p in existing_plans], default=0) + 1
        for p in existing_plans:
            p.is_active = False

        bg_music = (
            AudioTrackSpec(
                asset_id=soundtrack_asset.id,
                volume=request.background_music_volume,
                original_audio_volume=request.original_audio_volume,
                mute_original_audio=request.mute_original_audio,
                preserve_speech=True,
                duck_under_speech=request.duck_music_under_dialogue,
                fade_in_seconds=0.5,
                fade_out_seconds=1.2,
            )
            if soundtrack_asset is not None
            else None
        )
        vo_spec = (
            VoiceoverTrackSpec(
                asset_id=dialogue_asset.id,
                volume=request.dialogue_volume,
                duck_music_under_voiceover=request.duck_music_under_dialogue,
            )
            if dialogue_asset is not None and dialogue_asset.content_type.startswith("audio/")
            else None
        )

        plan_doc = EditingPlanDocument(
            project_id=project.id,
            user_prompt=request.prompt,
            editing_style=request.editing_style,
            plan_summary=ai_plan.plan_summary,
            storytelling_approach=ai_plan.storytelling_approach,
            aspect_ratio=request.aspect_ratio,
            width=width,
            height=height,
            target_fps=30,
            target_duration_seconds=request.target_duration_seconds,
            estimated_duration_seconds=sync_result.estimated_duration_seconds,
            clips=sync_result.clips,
            captions=captions,
            subtitles=SubtitleStyleSpec(
                enabled=bool(captions),
                style_id=sub_style_id,
                caption_script=request.caption_script,
            ),
            background_music=bg_music,
            audio_envelope=envelope,
            voiceover=vo_spec,
            beat_sync=sync_result.beat_sync,
            transition_intensity=trans_intensity_mapped,  # type: ignore[arg-type]
            reduced_flashing=request.reduced_flashing,
            recommendations=EditingRecommendations(
                pacing=ai_plan.narrative_structure,
                opening_strategy=ai_plan.opening_strategy,
                ending_strategy=ai_plan.ending_strategy,
                storytelling_notes=ai_plan.storytelling_approach,
            ),
            revision_number=next_version,
        )

        settings = get_settings()
        record = EditingPlan(
            project_id=project.id,
            version=next_version,
            prompt=request.prompt,
            editing_style=request.editing_style,
            aspect_ratio=request.aspect_ratio,
            target_duration_seconds=request.target_duration_seconds,
            status=PlanGenerationStatus.COMPLETED.value,
            stage=PlanGenerationStage.COMPLETED.value,
            progress_percent=100,
            summary=ai_plan.plan_summary,
            plan_json=plan_doc.model_dump(mode="json"),
            model_used=settings.GEMINI_MODEL,
            is_active=True,
        )
        db.add(record)
        db.commit()
        db.refresh(record)

        plan_read = EditingPlanRead(
            id=record.id,
            project_id=record.project_id,
            version=record.version,
            prompt=record.prompt,
            editing_style=record.editing_style,
            aspect_ratio=record.aspect_ratio,
            target_duration_seconds=record.target_duration_seconds,
            status=record.status,
            stage=record.stage,
            progress_percent=record.progress_percent,
            summary=record.summary,
            plan=plan_doc,
            model_used=record.model_used,
            error_message=record.error_message,
            is_active=record.is_active,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        return ViralReelResponse(
            plan=plan_read,
            narrative_structure=ai_plan.narrative_structure,
            detected_bpm=music_analysis.estimated_bpm if music_analysis else None,
            drop_timestamp_sec=drop_sec if soundtrack_asset else None,
            synced_cut_count=sync_result.synced_cut_count,
            dialogue_duration_sec=diag_end,
            notices=notices,
        )

    def _call_gemini_viral_director(
        self,
        *,
        request: ViralReelRequest,
        context_snapshot: ProjectContextSnapshot,
        visual_assets: list[MediaAsset],
        candidates: list[Any],
        image_insights: dict[str, dict[str, Any]],
        dialogue_info: DialogueAnalysisResult | None,
        music_analysis: MusicAnalysis | None,
        music_structure: MusicStructureSummary | None,
    ) -> _GeminiViralReelPlan:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to run Viral Reel Director.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        assets_payload = [
            {
                "asset_id": a.id,
                "filename": a.original_filename,
                "media_type": "image" if a.content_type.startswith("image/") else "video",
                "asset_role": a.asset_role or "other",
                "duration_seconds": a.duration_seconds,
                "image_insight": image_insights.get(a.id),
            }
            for a in visual_assets[:35]
        ]
        cand_payload = [
            {
                "asset_id": c.asset_id,
                "start_time": c.start_time,
                "end_time": c.end_time,
                "description": c.description,
                "importance": c.visual_importance_score,
            }
            for c in candidates[:30]
        ]
        diag_payload = (
            {
                "has_dialogue": dialogue_info.has_dialogue,
                "dialogue_end_sec": dialogue_info.dialogue_end_sec,
                "text": dialogue_info.romanized_text or dialogue_info.full_text,
                "phrases": [p.model_dump() for p in dialogue_info.phrases[:10]],
            }
            if dialogue_info
            else {"has_dialogue": False}
        )
        music_payload = (
            {
                "bpm": music_analysis.estimated_bpm,
                "is_reliable": music_analysis.is_reliable,
                "beats_sample": music_analysis.beat_timestamps[:30],
                "best_drop_sec": music_structure.best_drop_sec if music_structure else None,
                "drop_confidence": music_structure.drop_confidence if music_structure else 0.0,
            }
            if music_analysis
            else {"soundtrack": False}
        )

        prompt = (
            f"{context_snapshot.system_instruction}\n"
            f"User Instructions: {request.prompt}\n"
            f"Preferred Template: {request.narrative_template} | Style: {request.editing_style} | Target: {request.target_duration_seconds}s\n"
            f"Dialogue Context: {json.dumps(diag_payload)}\n"
            f"Music Context: {json.dumps(music_payload)}\n"
            f"Visual Assets: {json.dumps(assets_payload)}\n"
            f"Video Candidates: {json.dumps(cand_payload)}\n\n"
            "Rules:\n"
            "1. Select ONLY valid asset_id values from Visual Assets.\n"
            "2. For dialogue_first: keep music_intro_volume low (0.05-0.15) during dialogue, then ramp up to the beat drop with fast image/clip montage and flash_white/flash_black/zoom_punch.\n"
            "3. End with the strongest visual and controlled fade/hold.\n"
            "4. Never invent asset_ids, timestamps, or FFmpeg commands."
        )

        try:
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_GeminiViralReelPlan,
                    temperature=0.3,
                ),
            )
            return _GeminiViralReelPlan.model_validate_json(response.text or "")
        except genai_errors.APIError as exc:
            raise AppException(
                f"Viral Reel Gemini error: {exc}",
                status_code=502,
                error_code="gemini_api_error",
            ) from exc
        except Exception as exc:
            raise AppException(
                f"Viral Reel Director returned invalid output: {exc}",
                status_code=502,
                error_code="invalid_viral_reel_output",
            ) from exc
