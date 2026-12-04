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
from app.models.transcription import TranscriptionStatus
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.schemas.auto_edit import AutoEditRequest, AutoEditResponse
from app.schemas.editing_plan import (
    ALLOWED_TRANSITION_TYPES,
    OUTPUT_PROFILES,
    AudioTrackSpec,
    CaptionItemSpec,
    CaptionWordTiming,
    ClipTransitionSpec,
    EditingPlanDocument,
    EditingPlanRead,
    EditingRecommendations,
    SfxEventSpec,
    SfxType,
    SubtitleStyleSpec,
    TimelineClipSpec,
    TransitionType,
)
from app.schemas.transcription import TranscriptWord
from app.services.ai.project_context_builder import (
    ProjectContextBuilder,
    ProjectContextSnapshot,
)
from app.services.audio.beat_sync_service import BeatSynchronizationService
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageProvider
from app.services.transcription.subtitle_service import SubtitleSyncService
from app.services.transcription_service import get_latest_transcription
from app.services.video.candidate_segments import CandidateSegment, CandidateSegmentService

logger = get_logger(__name__)


class _GeminiAutoEditDecision(BaseModel):
    candidate_id: str = Field(description="Exact candidate_id from provided candidates.")
    source_start_sec: float = Field(ge=0.0, description="Trim start within candidate bounds.")
    source_end_sec: float = Field(ge=0.1, description="Trim end within candidate bounds.")
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    transition_type: Literal[
        "cut",
        "cross_dissolve",
        "fade_through_black",
        "wipe_left",
        "slide_left",
        "slide_right",
        "circle_open",
        "radial",
    ] = "cut"
    transition_duration_seconds: float = Field(default=0.0, ge=0.0, le=1.5)
    selection_reason: str = Field(default="", description="Brief editorial reason.")


class _GeminiTitleOverlay(BaseModel):
    text: str = Field(min_length=1, description="Short punchy 2-6 word hook or section title.")
    start_time: float = Field(ge=0.0, description="Timeline start in seconds.")
    end_time: float = Field(ge=0.2, description="Timeline end in seconds.")
    position: Literal["top", "center", "bottom"] = "top"
    style_id: Literal["classic", "bold", "pop", "minimal"] = "pop"


class _GeminiSfxSuggestion(BaseModel):
    time_sec: float = Field(ge=0.0, description="Timeline timestamp for SFX.")
    sfx_type: Literal["whoosh", "bass_drop", "riser", "impact", "pop"] = "whoosh"
    volume: float = Field(default=0.45, ge=0.1, le=1.0)
    label: str = ""


class _GeminiAutoEditPlan(BaseModel):
    plan_summary: str = Field(min_length=1)
    storytelling_approach: str = Field(min_length=1)
    opening_strategy: str = ""
    ending_strategy: str = ""
    pacing: str = "balanced"
    critique_notes: str = Field(
        default="", description="Self-critique improvements made during Pass 2 review."
    )
    decisions: list[_GeminiAutoEditDecision] = Field(min_length=1)
    title_overlays: list[_GeminiTitleOverlay] = Field(default_factory=list)
    sfx_suggestions: list[_GeminiSfxSuggestion] = Field(default_factory=list)


class AutoEditDirector:
    """
    One-Click AI Auto Edit Director.
    Reuses VideoAnalysis, CandidateSegmentService, MusicAnalysisService,
    BeatSynchronizationService, SubtitleSyncService, and EditingPlanDocument.
    """

    def __init__(
        self,
        music_service: MusicAnalysisService | None = None,
        beat_sync_service: BeatSynchronizationService | None = None,
        candidate_service: CandidateSegmentService | None = None,
    ) -> None:
        self.music_service = music_service or MusicAnalysisService()
        self.beat_sync_service = beat_sync_service or BeatSynchronizationService()
        self.candidate_service = candidate_service or CandidateSegmentService()

    def generate_auto_edit_plan(
        self,
        *,
        db: Session,
        project_id: str,
        request: AutoEditRequest,
        storage: StorageProvider,
    ) -> AutoEditResponse:
        project = get_project_or_404(db, project_id)
        notices: list[str] = []

        # 1. Load & validate selected visual assets
        assets = list(
            db.scalars(
                select(MediaAsset).where(
                    MediaAsset.project_id == project_id,
                    MediaAsset.id.in_(request.video_asset_ids),
                )
            ).all()
        )
        assets_by_id = {a.id: a for a in assets}
        missing_ids = [aid for aid in request.video_asset_ids if aid not in assets_by_id]
        if missing_ids:
            raise NotFoundError(f"Selected video asset(s) not found in project: {missing_ids}")

        # 2. Reuse completed VideoAnalysis results (never fabricate unanalyzed video understanding)
        assets_with_analyses: list[tuple[MediaAsset, VideoAnalysis]] = []
        unanalyzed_names: list[str] = []
        for aid in request.video_asset_ids:
            asset = assets_by_id[aid]
            if asset.content_type.startswith("image/"):
                # Images do not require video analysis; synthesize a single candidate below
                continue
            analysis = db.scalar(
                select(VideoAnalysis)
                .where(
                    VideoAnalysis.asset_id == aid,
                    VideoAnalysis.status == AnalysisStatus.COMPLETED.value,
                )
                .order_by(VideoAnalysis.created_at.desc())
                .limit(1)
            )
            if analysis is None:
                unanalyzed_names.append(asset.original_filename)
            else:
                assets_with_analyses.append((asset, analysis))

        if unanalyzed_names:
            raise ValidationError(
                "Please complete AI Video Analysis before Auto Edit for: "
                + ", ".join(unanalyzed_names)
            )

        candidates = self.candidate_service.build_candidates(assets_with_analyses)

        # Include any selected image assets as 3.0s visual candidates
        for idx, aid in enumerate(request.video_asset_ids):
            asset = assets_by_id[aid]
            if asset.content_type.startswith("image/"):
                candidates.append(
                    CandidateSegment(
                        candidate_id=f"cand_img_{idx}",
                        asset_id=asset.id,
                        original_filename=asset.original_filename,
                        asset_duration_seconds=3.0,
                        source_type="scene",
                        start_time=0.0,
                        end_time=3.0,
                        duration=3.0,
                        description=f"Still image {asset.original_filename}",
                        visual_importance_score=0.65,
                    )
                )

        if not candidates:
            raise ValidationError(
                "No valid candidate video segments found from completed video analyses."
            )

        # 3. Analyze soundtrack locally (with fingerprint caching) if provided
        music_analysis: MusicAnalysis | None = None
        soundtrack_asset: MediaAsset | None = None
        if request.soundtrack_asset_id:
            soundtrack_asset = db.scalar(
                select(MediaAsset).where(
                    MediaAsset.id == request.soundtrack_asset_id,
                    MediaAsset.project_id == project_id,
                )
            )
            if soundtrack_asset is None:
                raise NotFoundError("Selected soundtrack asset not found in project.")
            music_analysis = self.music_service.analyze_asset(db, soundtrack_asset, storage)
            if not music_analysis.is_reliable:
                notices.append(
                    "Soundtrack beat confidence is low; proceeding with editorial pacing without forced beat snapping."
                )

        # 4. Reconstruct full ProjectContextSnapshot & call Gemini Auto Edit Director
        context_snapshot = ProjectContextBuilder().build_context(
            db, project_id, selected_asset_ids=request.video_asset_ids
        )
        director_plan = self._call_gemini_director(
            request=request,
            candidates=candidates,
            music_analysis=music_analysis,
            context_snapshot=context_snapshot,
        )

        # 5. Validate every Gemini decision against real candidates & allowlists
        candidates_by_id = {c.candidate_id: c for c in candidates}
        raw_clips: list[TimelineClipSpec] = []
        for idx, dec in enumerate(director_plan.decisions):
            cand = candidates_by_id.get(dec.candidate_id)
            if cand is None:
                raise ValidationError(
                    f"AI Auto Edit Director referenced unknown candidate_id '{dec.candidate_id}'."
                )

            s_start = round(max(cand.start_time, dec.source_start_sec), 3)
            s_end = round(min(cand.end_time, dec.source_end_sec), 3)
            if s_end <= s_start + 0.15:
                s_start = cand.start_time
                s_end = cand.end_time
            if s_end <= s_start:
                raise ValidationError(
                    f"Invalid source timestamps for candidate '{dec.candidate_id}'."
                )

            trans_type: TransitionType = (
                dec.transition_type
                if dec.transition_type in ALLOWED_TRANSITION_TYPES
                else "cut"
            )
            trans_dur = (
                round(max(0.0, min(1.5, dec.transition_duration_seconds)), 3)
                if trans_type != "cut"
                else 0.0
            )
            asset = assets_by_id[cand.asset_id]
            item_type = "image" if asset.content_type.startswith("image/") else "video"
            speed = round(max(0.5, min(2.0, dec.playback_speed)), 2)

            raw_clips.append(
                TimelineClipSpec(
                    id=str(uuid.uuid4()),
                    sequence_index=idx,
                    candidate_id=cand.candidate_id,
                    asset_id=cand.asset_id,
                    original_filename=cand.original_filename,
                    item_type=item_type,
                    track_type="V1",
                    source_start_sec=s_start,
                    source_end_sec=s_end,
                    playback_speed=speed,
                    selection_reason=dec.selection_reason or cand.description,
                    transition_after="cut",
                    transition=ClipTransitionSpec(
                        type=trans_type,
                        duration_seconds=trans_dur,
                        transition_alignment="beat" if request.beat_sync_enabled else "center",
                        enabled=trans_type != "cut" and trans_dur > 0,
                    ),
                    volume=0.0 if request.audio.mute_original_audio else request.audio.original_audio_volume,
                    muted=request.audio.mute_original_audio,
                    enabled=True,
                )
            )

        # 6. Deterministic Beat Synchronization & Cumulative Offset Calculation
        asset_durations = {
            a.id: (3.0 if a.content_type.startswith("image/") else float(a.duration_seconds or 0.0))
            for a in assets
        }
        sync_result = self.beat_sync_service.synchronize(
            clips=raw_clips,
            asset_durations=asset_durations,
            music_analysis=music_analysis,
            target_duration_seconds=request.target_duration_seconds,
            enabled=request.beat_sync_enabled,
            strength=request.beat_sync_strength,
            editing_style=request.editing_style,
            transition_intensity=request.transition_intensity,
        )

        if sync_result.estimated_duration_seconds < request.target_duration_seconds * 0.75:
            notices.append(
                f"Available analyzed footage produced {sync_result.estimated_duration_seconds:.1f}s "
                f"of content (target was {request.target_duration_seconds:.1f}s)."
            )

        # 7. Integrate Captions (reuse cached transcripts, never retranscribe unnecessarily)
        captions: list[CaptionItemSpec] = []
        captions_enabled = request.caption_style != "off"
        sub_style_id = (
            request.caption_style if request.caption_style != "off" else "classic"
        )
        if captions_enabled:
            sub_service = SubtitleSyncService()
            for clip in sync_result.clips:
                if clip.item_type != "video":
                    continue
                tr = get_latest_transcription(db, clip.asset_id)
                if tr is None or tr.status != TranscriptionStatus.COMPLETED.value:
                    continue
                words_raw = tr.words_json or []
                words = [TranscriptWord.model_validate(w) for w in words_raw]
                if not words:
                    continue
                mapped = sub_service.map_words_for_clip(
                    words=words,
                    clip=clip,
                    clip_local=False,
                    script_mode=request.caption_script,
                )
                cues = sub_service.group_words_into_cues(mapped)
                for c_idx, cue in enumerate(cues):
                    captions.append(
                        CaptionItemSpec(
                            caption_id=f"cap_{clip.sequence_index}_{c_idx}",
                            text=cue.text,
                            start_time=cue.start_time,
                            end_time=cue.end_time,
                            style_id=sub_style_id,
                            position="bottom",
                            words=[
                                CaptionWordTiming(text=w.text, start=w.start, end=w.end)
                                for w in cue.words
                            ],
                        )
                    )
            if not captions and not director_plan.title_overlays:
                notices.append(
                    "Captions requested, but no completed speech transcripts were found for the selected clips."
                )

        # Merge AI Director's punchy hook/section title overlays when timeline duration permits
        max_dur = max(0.5, sync_result.estimated_duration_seconds)
        for ov_idx, ov in enumerate(director_plan.title_overlays[:4]):
            s_t = round(max(0.0, min(ov.start_time, max_dur - 0.3)), 3)
            e_t = round(min(max_dur, max(s_t + 0.4, ov.end_time)), 3)
            if e_t <= s_t + 0.25:
                continue
            captions.append(
                CaptionItemSpec(
                    caption_id=f"hook_title_{ov_idx}",
                    text=ov.text.strip(),
                    start_time=s_t,
                    end_time=e_t,
                    style_id=ov.style_id,
                    position=ov.position,
                    position_x=50.0,
                    position_y=18.0 if ov.position == "top" else (50.0 if ov.position == "center" else 84.0),
                    font_size=54 if ov.style_id == "pop" else 48,
                )
            )
        if captions:
            captions_enabled = True

        # Build validated SFX events (director suggestions + transition whooshes for dynamic styles)
        sfx_events: list[SfxEventSpec] = []
        allowed_sfx: tuple[SfxType, ...] = ("whoosh", "bass_drop", "riser", "impact", "pop")
        for sfx in director_plan.sfx_suggestions[:10]:
            if 0.0 <= sfx.time_sec < max_dur - 0.1 and sfx.sfx_type in allowed_sfx:
                sfx_events.append(
                    SfxEventSpec(
                        time_sec=round(sfx.time_sec, 3),
                        sfx_type=sfx.sfx_type,
                        duration_sec=0.45,
                        volume=round(sfx.volume, 2),
                        label=sfx.label or sfx.sfx_type,
                    )
                )
        if not sfx_events and any(
            k in request.editing_style.lower() for k in ("viral", "energetic", "music")
        ):
            for clip in sync_result.clips[:-1]:
                if clip.transition.enabled and clip.transition.type != "cut":
                    t_at = max(0.0, clip.timeline_start_sec + clip.clip_duration_seconds - clip.transition.duration_seconds)
                    if t_at < max_dur - 0.15:
                        sfx_events.append(
                            SfxEventSpec(
                                time_sec=round(t_at, 3),
                                sfx_type="whoosh",
                                duration_sec=0.4,
                                volume=0.35,
                                label="Transition whoosh",
                            )
                        )

        # 8. Build canonical EditingPlanDocument & persist new immutable revision
        width, height = OUTPUT_PROFILES.get(request.aspect_ratio, (1080, 1920))
        existing_plans = list(
            db.scalars(
                select(EditingPlan).where(EditingPlan.project_id == project.id)
            ).all()
        )
        next_version = max([p.version for p in existing_plans], default=0) + 1
        for p in existing_plans:
            p.is_active = False

        bg_music = (
            AudioTrackSpec(
                asset_id=soundtrack_asset.id,
                volume=request.audio.background_music_volume,
                original_audio_volume=request.audio.original_audio_volume,
                mute_original_audio=request.audio.mute_original_audio,
                preserve_speech=request.audio.preserve_speech,
                duck_under_speech=request.audio.duck_under_speech,
                fade_in_seconds=request.audio.fade_in_seconds,
                fade_out_seconds=request.audio.fade_out_seconds,
                start_offset_seconds=request.audio.start_offset_seconds,
                loop_to_fit=request.audio.loop_to_fit,
            )
            if soundtrack_asset is not None
            else None
        )

        plan_doc = EditingPlanDocument(
            project_id=project.id,
            user_prompt=request.prompt,
            editing_style=request.editing_style,
            plan_summary=director_plan.plan_summary,
            storytelling_approach=director_plan.storytelling_approach,
            aspect_ratio=request.aspect_ratio,
            width=width,
            height=height,
            target_fps=30,
            target_duration_seconds=request.target_duration_seconds,
            estimated_duration_seconds=sync_result.estimated_duration_seconds,
            insufficient_footage_notice=" ".join(notices) if notices else None,
            clips=sync_result.clips,
            captions=captions,
            sfx_events=sfx_events,
            subtitles=SubtitleStyleSpec(
                enabled=captions_enabled,
                style_id=sub_style_id,
                caption_script=request.caption_script,
            ),
            background_music=bg_music,
            beat_sync=sync_result.beat_sync,
            transition_intensity=request.transition_intensity,
            recommendations=EditingRecommendations(
                pacing=director_plan.pacing,
                opening_strategy=director_plan.opening_strategy,
                ending_strategy=director_plan.ending_strategy,
                storytelling_notes=director_plan.storytelling_approach,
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
            summary=director_plan.plan_summary,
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
        return AutoEditResponse(
            plan=plan_read,
            beat_sync_applied=sync_result.beat_sync.enabled,
            synced_cut_count=sync_result.synced_cut_count,
            music_confidence=music_analysis.confidence if music_analysis else None,
            notices=notices,
        )

    def _call_gemini_director(
        self,
        *,
        request: AutoEditRequest,
        candidates: list[CandidateSegment],
        music_analysis: MusicAnalysis | None,
        context_snapshot: ProjectContextSnapshot | None = None,
    ) -> _GeminiAutoEditPlan:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to run AI Auto Edit.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        cand_payload = [
            {
                "candidate_id": c.candidate_id,
                "filename": c.original_filename,
                "start_time": c.start_time,
                "end_time": c.end_time,
                "duration": c.duration,
                "importance": c.visual_importance_score,
                "description": c.description,
                "shot_type": c.shot_type,
            }
            for c in candidates
        ]
        music_payload: dict[str, Any] = {"soundtrack": False}
        if music_analysis is not None:
            music_payload = {
                "soundtrack": True,
                "duration": music_analysis.duration,
                "estimated_bpm": music_analysis.estimated_bpm,
                "confidence": music_analysis.confidence,
                "is_reliable": music_analysis.is_reliable,
                "beat_timestamps_sample": music_analysis.beat_timestamps[:40],
                "musical_sections": music_analysis.musical_sections[:16],
            }

        mode_inst = (
            context_snapshot.system_instruction
            if context_snapshot is not None
            else "You are the ClipGemini AI Auto Edit Director."
        )
        brief_json = (
            json.dumps(context_snapshot.creative_brief)
            if context_snapshot is not None
            else "{}"
        )
        prompt = (
            f"{mode_inst} (Pass 1: Draft Cut)\n"
            f"User instructions: {request.prompt}\n"
            f"Creative brief: {brief_json}\n"
            f"Target duration: {request.target_duration_seconds}s | Aspect ratio: {request.aspect_ratio}\n"
            f"Editing style: {request.editing_style} | Transition intensity: {request.transition_intensity}\n"
            f"Music analysis: {json.dumps(music_payload)}\n"
            f"Candidate video segments: {json.dumps(cand_payload)}\n\n"
            "Rules:\n"
            "1. Select a cohesive narrative sequence using ONLY exact candidate_id values from the list.\n"
            "2. Keep source_start_sec and source_end_sec strictly within each candidate's [start_time, end_time].\n"
            "3. Allowed transition_type values: cut, cross_dissolve, fade_through_black, wipe_left, slide_left, slide_right, circle_open, radial.\n"
            "4. For viral/energetic styles: start with the highest-importance visual hook (1.0s-2.2s), mix hard cuts on strong beats with varied transitions (slide_left, wipe_left, circle_open, cross_dissolve), add 1-3 punchy title_overlays, and add sfx_suggestions (whoosh, bass_drop, impact, riser, pop).\n"
            "5. Never invent candidate IDs, timestamps, or FFmpeg commands."
        )

        try:
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_GeminiAutoEditPlan,
                    temperature=0.3,
                ),
            )
            draft_plan = _GeminiAutoEditPlan.model_validate_json(response.text or "")
        except genai_errors.APIError as exc:
            raise AppException(
                f"Auto Edit Gemini error: {exc}",
                status_code=502,
                error_code="gemini_api_error",
            ) from exc
        except Exception as exc:
            raise AppException(
                f"Auto Edit Director returned an invalid response: {exc}",
                status_code=502,
                error_code="invalid_director_output",
            ) from exc

        # Pass 2: Iterative Self-Critique & Director Polish
        critique_prompt = (
            "You are the ClipGemini Senior Finishing Editor (Pass 2: Critique & Polish).\n"
            f"Original User Request: {request.prompt}\n"
            f"Style: {request.editing_style} | Target Duration: {request.target_duration_seconds}s\n"
            f"Music Analysis: {json.dumps(music_payload)}\n"
            f"Available Candidates: {json.dumps(cand_payload)}\n"
            f"Pass 1 Draft Plan: {draft_plan.model_dump_json()}\n\n"
            "Critique Pass 1 and return a polished final plan:\n"
            "1. Ensure the first clip grabs attention immediately (<= 2.2s for viral/energetic).\n"
            "2. Ensure transitions are varied and purposeful (do not repeat the exact same transition on every cut; combine beat-synced hard cuts with slide_left, slide_right, wipe_left, cross_dissolve, circle_open, radial, or fade_through_black).\n"
            "3. Ensure 1-3 crisp title_overlays (2-5 words each, high impact) and well-timed sfx_suggestions (bass_drop on hook/drop, whoosh on slide/wipe transitions) are included.\n"
            "4. Keep ALL candidate_id values and [source_start_sec, source_end_sec] strictly valid within the provided candidates.\n"
            "5. Summarize what you improved in critique_notes."
        )
        try:
            polish_resp = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=[critique_prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_GeminiAutoEditPlan,
                    temperature=0.2,
                ),
            )
            return _GeminiAutoEditPlan.model_validate_json(polish_resp.text or "")
        except Exception as exc:
            logger.warning("Pass 2 director polish skipped; using Pass 1 draft: %s", exc)
            return draft_plan
