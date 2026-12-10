from datetime import datetime, timezone
import json
from typing import Any
import uuid

from google import genai
from google.genai import types
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.models.editing_plan import (
    EditingPlan,
    PlanGenerationStage,
    PlanGenerationStatus,
)
from app.models.media_asset import MediaAsset
from app.models.music_analysis import MusicAnalysis
from app.models.reference_style import ReferenceStyleProfile
from app.models.transcription import TranscriptionStatus
from app.schemas.creative_director import (
    CREATIVE_DIRECTOR_SCHEMA_VERSION,
    CreativeDirectorGeminiOutput,
    CreativeDirectorRequest,
    CreativeDirectorResponse,
    DirectorOverlayGraphicDecision,
    DirectorSegmentDecision,
    DirectorTextDecision,
)
from app.schemas.editing_plan import (
    ALLOWED_MOTION_EFFECTS,
    ALLOWED_TRANSITION_TYPES,
    OUTPUT_PROFILES,
    AudioTrackSpec,
    BeatSyncSettings,
    CaptionItemSpec,
    CaptionWordTiming,
    ClipTransitionSpec,
    EditingPlanDocument,
    EditingPlanRead,
    EditingRecommendations,
    MotionSpec,
    OverlayGraphicSpec,
    StoryboardSceneSpec,
    SubtitleStyleSpec,
    TimelineClipSpec,
)
from app.schemas.transcription import TranscriptWord
from app.services import editing_plan_service
from app.services.ai.motion_recipes import MOTION_RECIPES
from app.services.ai.project_context_builder import ProjectContextBuilder
from app.services.ai.structured_output import run_gemini_structured_with_recovery
from app.services.audio.beat_sync_service import BeatSynchronizationService
from app.services.project_service import get_project_or_404
from app.services.stock.discovery_service import StockMediaDiscoveryService
from app.services.storage.base import StorageProvider
from app.services.transcription.subtitle_service import SubtitleSyncService
from app.services.transcription_service import get_latest_transcription
from app.services.video.footage_catalogue_service import UnifiedFootageCatalogueService

logger = get_logger(__name__)

# Backward-compatible internal aliases backed by the single canonical schema
_CreativeDirectorGeminiOutput = CreativeDirectorGeminiOutput
_DirectorSegmentDecision = DirectorSegmentDecision
_DirectorTextDecision = DirectorTextDecision
_DirectorOverlayGraphicDecision = DirectorOverlayGraphicDecision


class AICreativeDirector:
    """
    Central Creative Director coordinating ReferenceStyleProfile, unified multi-video catalogue,
    motion recipes, stock discovery provenance, real word-synced captions, and the canonical EditingPlanDocument.
    """

    def __init__(
        self,
        context_builder: ProjectContextBuilder | None = None,
        catalogue_service: UnifiedFootageCatalogueService | None = None,
        stock_service: StockMediaDiscoveryService | None = None,
        beat_sync_service: BeatSynchronizationService | None = None,
    ) -> None:
        self.context_builder = context_builder or ProjectContextBuilder()
        self.catalogue_service = catalogue_service or UnifiedFootageCatalogueService()
        self.stock_service = stock_service or StockMediaDiscoveryService()
        self.beat_sync_service = beat_sync_service or BeatSynchronizationService()

    def generate_plan(
        self,
        *,
        db: Session,
        project_id: str,
        request: CreativeDirectorRequest,
        storage: StorageProvider | None = None,
    ) -> CreativeDirectorResponse:
        get_project_or_404(db, project_id)
        settings = get_settings()
        warnings: list[str] = []

        # 1. Reconstruct persistent project context & inspect ReferenceStyleProfile
        ctx = self.context_builder.build_context(db, project_id)
        catalogue = self.catalogue_service.build_project_catalogue(db, project_id)

        assets = list(
            db.scalars(
                select(MediaAsset).where(MediaAsset.project_id == project_id)
            ).all()
        )
        source_assets = {
            a.id: a
            for a in assets
            if (a.asset_role or "other") != "reference_reel"
        }
        if not any(
            a.content_type.startswith(("video/", "image/")) for a in source_assets.values()
        ):
            raise ValidationError(
                "Upload at least one source video or image before running the AI Creative Director."
            )

        if catalogue["unanalyzed_video_ids"]:
            warnings.append(
                f"{len(catalogue['unanalyzed_video_ids'])} video(s) lack deep visual analysis; analyze them for richer scene selection."
            )

        ref_profile_row = db.scalar(
            select(ReferenceStyleProfile).where(
                ReferenceStyleProfile.project_id == project_id,
                ReferenceStyleProfile.status == "completed",
            )
        )
        ref_profile = (
            ref_profile_row.profile_json
            if (request.use_reference_style and ref_profile_row and ref_profile_row.profile_json)
            else None
        )

        # 2. Optional stock media suggestions / bounded auto-import
        suggested_queries: list[dict[str, Any]] = []
        stock_added_ids: list[str] = []
        if request.allow_stock_media:
            try:
                q_list = self.stock_service.suggest_queries(
                    db=db,
                    project_id=project_id,
                    user_prompt=request.prompt,
                    max_queries=4,
                )
                suggested_queries = [q.model_dump(mode="json") for q in q_list]
                if request.mode == "auto" and storage is not None:
                    for q_item in q_list[:2]:
                        sres = self.stock_service.search(
                            query=q_item.query,
                            media_type=q_item.media_type,
                            orientation="portrait" if request.aspect_ratio == "9:16" else "all",
                            limit=3,
                        )
                        if sres.results:
                            try:
                                st_asset, _ = self.stock_service.select_and_download(
                                    db=db,
                                    project_id=project_id,
                                    candidate=sres.results[0],
                                    storage=storage,
                                )
                                source_assets[st_asset.id] = st_asset
                                stock_added_ids.append(st_asset.id)
                            except Exception as exc:
                                warnings.append(f"Skipped stock download '{q_item.query}': {exc}")
            except Exception as exc:
                warnings.append(f"Stock discovery notice: {exc}")

        # 3. Validate soundtrack (explicitly blocking reference reel audio)
        bg_music_spec: AudioTrackSpec | None = None
        beat_sync_spec: BeatSyncSettings | None = None
        if request.soundtrack_asset_id:
            bg_asset = source_assets.get(request.soundtrack_asset_id)
            if bg_asset is None:
                raise ValidationError(
                    "Selected soundtrack cannot be a reference reel and must belong to the project."
                )
            bg_music_spec = AudioTrackSpec(
                asset_id=bg_asset.id,
                volume=request.background_music_volume,
                original_audio_volume=request.original_audio_volume,
                preserve_speech=request.preserve_speech,
                duck_under_speech=request.duck_under_speech,
            )
            ma = db.scalar(
                select(MusicAnalysis)
                .where(MusicAnalysis.asset_id == bg_asset.id)
                .order_by(MusicAnalysis.created_at.desc())
                .limit(1)
            )
            if ma and ma.beat_timestamps_json:
                beat_sync_spec = BeatSyncSettings(
                    enabled=True,
                    strength="balanced",
                    bpm=ma.estimated_bpm,
                    beat_timestamps=[float(x) for x in ma.beat_timestamps_json],
                    confidence=float(ma.confidence or 0.0),
                    is_reliable=bool(ma.is_reliable),
                )

        # 4. Call Gemini Creative Director with canonical schema & bounded validation recovery
        correlation_id = str(uuid.uuid4())
        ai_out = self._call_gemini_director(
            settings=settings,
            request=request,
            ctx_snapshot=ctx.model_dump(mode="json"),
            catalogue=catalogue,
            source_assets=source_assets,
            ref_profile=ref_profile,
            correlation_id=correlation_id,
        )

        # 5. Strict validation of asset IDs, reference exclusion, and source timestamps
        clips: list[TimelineClipSpec] = []
        storyboard: list[StoryboardSceneSpec] = []
        cursor_sec = 0.0
        for idx, seg in enumerate(ai_out.segments):
            asset = source_assets.get(seg.asset_id)
            if asset is None:
                raise ValidationError(
                    f"AI Creative Director referenced invalid or forbidden asset_id '{seg.asset_id}'.",
                    details={"correlation_id": correlation_id, "field_location": f"segments.{idx}.asset_id"},
                )
            if asset.content_type.startswith("audio/"):
                raise ValidationError(
                    f"Audio asset '{asset.original_filename}' cannot be placed on video timeline track.",
                    details={"correlation_id": correlation_id, "field_location": f"segments.{idx}.asset_id"},
                )
            is_img = asset.content_type.startswith("image/")
            max_dur = float(asset.duration_seconds or 10.0)
            if not is_img and seg.source_end_sec > max_dur + 0.05:
                raise ValidationError(
                    f"AI proposed invalid out-point {seg.source_end_sec}s > asset duration {max_dur}s for '{asset.original_filename}'.",
                    details={"correlation_id": correlation_id, "field_location": f"segments.{idx}.source_end_sec"},
                )
            if seg.source_end_sec <= seg.source_start_sec:
                raise ValidationError(
                    "Segment out-point must exceed in-point.",
                    details={"correlation_id": correlation_id, "field_location": f"segments.{idx}.source_end_sec"},
                )

            clip_dur = round((seg.source_end_sec - seg.source_start_sec) / seg.playback_speed, 3)
            eff = seg.motion_effect if seg.motion_effect in ALLOWED_MOTION_EFFECTS else "zoom_in"
            trans_t = seg.transition_type if seg.transition_type in ALLOWED_TRANSITION_TYPES else "cut"
            trans_dur = (
                min(seg.transition_duration_seconds, clip_dur * 0.4)
                if trans_t != "cut"
                else 0.0
            )
            fit_mode = "blur_bg" if seg.motion_recipe == "bg_blur_spotlight" else "cover"

            clips.append(
                TimelineClipSpec(
                    sequence_index=idx,
                    candidate_id=seg.candidate_id,
                    asset_id=asset.id,
                    original_filename=asset.original_filename,
                    item_type="image" if is_img else "video",
                    track_type=seg.track_type,
                    source_start_sec=round(seg.source_start_sec, 3),
                    source_end_sec=round(
                        min(seg.source_end_sec, max_dur) if not is_img else seg.source_end_sec,
                        3,
                    ),
                    clip_duration_seconds=clip_dur,
                    timeline_start_sec=round(cursor_sec, 3),
                    playback_speed=seg.playback_speed,
                    selection_reason=seg.rationale or "Selected by AI Creative Director",
                    fit_mode=fit_mode,
                    transition=ClipTransitionSpec(
                        type=trans_t,  # type: ignore[arg-type]
                        duration_seconds=round(trans_dur, 3),
                        enabled=trans_t != "cut",
                    ),
                    motion=MotionSpec(
                        effect=eff,  # type: ignore[arg-type]
                        intensity=seg.motion_intensity,
                    ),
                )
            )
            storyboard.append(
                StoryboardSceneSpec(
                    scene_id=seg.shot_id or f"shot_{idx + 1}",
                    purpose=seg.creative_purpose or f"Beat {idx + 1}",
                    duration_seconds=clip_dur,
                    asset_ids=[asset.id],
                    asset_roles=[asset.asset_role or "other"],
                    visual_composition=seg.broll_requirement or seg.rationale,
                    voiceover_cue=seg.dialogue_reference,
                    motion_effect=eff,  # type: ignore[arg-type]
                    transition=trans_t,  # type: ignore[arg-type]
                    cta_strategy=seg.rationale,
                )
            )
            cursor_sec += clip_dur - trans_dur

        if not clips:
            raise ValidationError("AI Creative Director produced no valid timeline clips.")

        # 6. Preserve REAL manual user captions (filter out "New caption" placeholders),
        #    synthesize real word-timed speech captions via SubtitleSyncService, and add text hierarchy overlays.
        prev_plans = editing_plan_service.list_project_plans(db, project_id)
        prev_plan = prev_plans[0] if prev_plans else None
        existing_captions: list[CaptionItemSpec] = []
        if prev_plan and prev_plan.plan_json:
            try:
                prev_doc = EditingPlanDocument.model_validate(prev_plan.plan_json)
                existing_captions = [
                    c
                    for c in prev_doc.captions
                    if c.manually_edited and c.text.strip().lower() != "new caption"
                ]
            except Exception:
                pass

        sub_svc = SubtitleSyncService()
        generated_speech_captions: list[CaptionItemSpec] = []
        missing_transcript_asset_ids: list[str] = []

        if request.caption_style != "off":
            seen_assets_tx: set[str] = set()
            for clip in clips:
                if clip.item_type != "video":
                    continue
                latest_tr = get_latest_transcription(db, clip.asset_id)
                if (
                    latest_tr is None
                    or latest_tr.status != TranscriptionStatus.COMPLETED.value
                    or not latest_tr.words_json
                ):
                    if clip.asset_id not in seen_assets_tx:
                        seen_assets_tx.add(clip.asset_id)
                        missing_transcript_asset_ids.append(clip.asset_id)
                    continue

                use_rom = (
                    request.caption_script == "roman"
                    or (
                        request.caption_script == "auto"
                        and latest_tr.romanization_status == "completed"
                        and bool(latest_tr.romanized_words_json)
                    )
                ) and bool(latest_tr.romanized_words_json)
                raw_words = [
                    TranscriptWord.model_validate(w)
                    for w in (latest_tr.romanized_words_json if use_rom else latest_tr.words_json)
                ]
                mapped = sub_svc.map_words_for_clip(words=raw_words, clip=clip, clip_local=False)
                cues = sub_svc.group_words_into_cues(mapped)
                for cue in cues:
                    overlaps_manual = any(
                        not (cue.end <= m.start_time or cue.start >= m.end_time)
                        for m in existing_captions
                    )
                    if overlaps_manual:
                        continue
                    cue_words = [
                        CaptionWordTiming(text=w.text, start=w.start, end=w.end)
                        for w in mapped
                        if w.start >= cue.start - 0.01 and w.end <= cue.end + 0.01
                    ]
                    generated_speech_captions.append(
                        CaptionItemSpec(
                            text=cue.text,
                            romanized_text=cue.text if use_rom else None,
                            original_text=None if use_rom else cue.text,
                            start_time=cue.start,
                            end_time=cue.end,
                            style_id=request.caption_style,  # type: ignore[arg-type]
                            position="bottom",
                            font_size=48,
                            words=cue_words,
                        )
                    )

            if not generated_speech_captions and missing_transcript_asset_ids:
                warnings.append(
                    "Speech captions requested, but selected video clips lack completed ElevenLabs transcripts. "
                    "Transcribe source footage to populate real spoken captions."
                )

        existing_captions.extend(generated_speech_captions)

        for ov in ai_out.text_overlays:
            if ov.end_time > ov.start_time and ov.text.strip():
                fs = 72 if ov.text_role == "headline" else (46 if ov.text_role == "supporting" else 34)
                existing_captions.append(
                    CaptionItemSpec(
                        text=ov.text.strip(),
                        start_time=round(ov.start_time, 3),
                        end_time=round(ov.end_time, 3),
                        style_id=request.caption_style if request.caption_style != "off" else "bold",  # type: ignore[arg-type]
                        position=ov.position,
                        font_size=fs,
                        text_color=ov.text_color,
                        text_role=ov.text_role,
                        entry_animation=ov.entry_animation,
                    )
                )

        existing_captions.sort(key=lambda c: c.start_time)

        overlay_graphics: list[OverlayGraphicSpec] = []
        for og in ai_out.overlay_graphics:
            if og.asset_id and og.asset_id not in source_assets:
                raise ValidationError(
                    f"Overlay graphic referenced invalid or forbidden asset_id '{og.asset_id}'."
                )
            if og.end_time > og.start_time:
                overlay_graphics.append(
                    OverlayGraphicSpec(
                        recipe_id=og.recipe_id,
                        title=og.title,
                        subtitle=og.subtitle,
                        metric_value=og.metric_value,
                        start_time=round(og.start_time, 3),
                        end_time=round(og.end_time, 3),
                        position=og.position,
                        asset_id=og.asset_id,
                    )
                )

        # 7. Attach Stock Attribution Manifest
        credits = self.stock_service.get_credits_manifest(db, project_id)
        credits_list = [
            {
                "provider": c.provider,
                "creator": c.creator,
                "license": c.license_name,
                "source_url": c.source_url,
                "attribution": c.attribution_requirements,
            }
            for c in credits.credits
        ]

        w, h = OUTPUT_PROFILES[request.aspect_ratio]
        max_ver = (
            db.scalar(
                select(func.coalesce(func.max(EditingPlan.version), 0)).where(
                    EditingPlan.project_id == project_id
                )
            )
            or 0
        )
        new_version = int(max_ver) + 1
        est_dur = round(max(0.1, cursor_sec), 3)

        doc = EditingPlanDocument(
            schema_version=CREATIVE_DIRECTOR_SCHEMA_VERSION,
            pipeline_mode=request.pipeline_mode,
            project_id=project_id,
            user_prompt=request.prompt,
            editing_style=request.editing_style,
            plan_summary=ai_out.plan_summary,
            storytelling_approach=ai_out.opening_strategy,
            aspect_ratio=request.aspect_ratio,
            width=w,
            height=h,
            target_duration_seconds=request.target_duration_seconds,
            estimated_duration_seconds=est_dur,
            clips=clips,
            overlay_graphics=overlay_graphics,
            captions=existing_captions,
            storyboard=storyboard,
            recommendations=EditingRecommendations(
                pacing=ai_out.pacing,
                storytelling_notes=ai_out.storytelling_notes,
                opening_strategy=ai_out.opening_strategy,
                ending_strategy=ai_out.ending_strategy,
            ),
            subtitles=SubtitleStyleSpec(
                enabled=request.caption_style != "off",
                style_id=request.caption_style if request.caption_style != "off" else "bold",  # type: ignore[arg-type]
                caption_script=request.caption_script,
            ),
            background_music=bg_music_spec,
            beat_sync=beat_sync_spec,
            reference_inspired=bool(ref_profile),
            reference_profile_id=ref_profile_row.id if (ref_profile and ref_profile_row) else None,
            creative_rationale=ai_out.storytelling_notes,
            credits_manifest=credits_list,
            revision_number=new_version,
            created_at=datetime.now(timezone.utc).isoformat(),
            generation_status="completed",
        )

        plan_row = EditingPlan(
            project_id=project_id,
            version=new_version,
            prompt=request.prompt,
            editing_style=request.editing_style,
            aspect_ratio=request.aspect_ratio,
            target_duration_seconds=request.target_duration_seconds,
            status=PlanGenerationStatus.COMPLETED.value,
            stage=PlanGenerationStage.COMPLETED.value,
            progress_percent=100,
            summary=ai_out.plan_summary,
            plan_json=doc.model_dump(mode="json"),
            model_used=settings.GEMINI_MODEL,
            is_active=True,
        )
        db.add(plan_row)
        db.commit()
        db.refresh(plan_row)

        return CreativeDirectorResponse(
            project_id=project_id,
            correlation_id=correlation_id,
            schema_version=CREATIVE_DIRECTOR_SCHEMA_VERSION,
            lifecycle_status="applied",
            plan=EditingPlanRead(
                id=plan_row.id,
                project_id=plan_row.project_id,
                version=plan_row.version,
                prompt=plan_row.prompt,
                editing_style=plan_row.editing_style,
                aspect_ratio=plan_row.aspect_ratio,
                target_duration_seconds=plan_row.target_duration_seconds,
                status=plan_row.status,
                stage=plan_row.stage,
                progress_percent=plan_row.progress_percent,
                summary=plan_row.summary,
                plan=doc,
                model_used=plan_row.model_used,
                error_message=plan_row.error_message,
                is_active=plan_row.is_active,
                created_at=plan_row.created_at,
                updated_at=plan_row.updated_at,
            ),
            mode=request.mode,
            reference_inspired=bool(ref_profile),
            captions_generated_count=len(generated_speech_captions),
            missing_transcript_asset_ids=missing_transcript_asset_ids,
            suggested_stock_queries=suggested_queries,
            stock_assets_added=stock_added_ids,
            credits_manifest=credits_list,
            warnings=warnings,
        )

    def _call_gemini_director(
        self,
        *,
        settings: Any,
        request: CreativeDirectorRequest,
        ctx_snapshot: dict[str, Any],
        catalogue: dict[str, Any],
        source_assets: dict[str, MediaAsset],
        ref_profile: dict[str, Any] | None,
        correlation_id: str = "",
    ) -> CreativeDirectorGeminiOutput:
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is required for the AI Creative Director.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        compact_sources = [
            {
                "asset_id": a.id,
                "filename": a.original_filename,
                "role": a.asset_role,
                "media_type": (
                    "image"
                    if a.content_type.startswith("image/")
                    else ("audio" if a.content_type.startswith("audio/") else "video")
                ),
                "duration_seconds": float(a.duration_seconds or 4.0),
            }
            for a in source_assets.values()
            if not a.content_type.startswith("audio/")
        ]

        recipes_summary = [
            {"recipe_id": r.recipe_id, "use_for": r.recommended_for}
            for r in MOTION_RECIPES.values()
        ]

        prompt = (
            f"{ctx_snapshot.get('system_instruction', '')}\n\n"
            "You are the ClipGemini AI Creative Director. Produce ONE cohesive storyboard and editing plan "
            "using ONLY provided source asset_ids and valid source timestamps [0, asset.duration_seconds].\n"
            "NEVER output FFmpeg commands. NEVER invent asset_ids. NEVER select reference_reel assets.\n"
            "Select varied motion_effect, motion_recipe, transition_type, and overlay_graphics matched to story & dialogue.\n\n"
            f"User Instruction: {request.prompt}\n"
            f"Target Duration: {request.target_duration_seconds}s | Aspect Ratio: {request.aspect_ratio} | Style: {request.editing_style}\n"
            f"Motion Recipes: {json.dumps(recipes_summary)}\n"
            f"Reference Style Profile: {json.dumps(ref_profile)[:3500] if ref_profile else 'None — use original best-practice pacing'}\n"
            f"Source Assets: {json.dumps(compact_sources)}\n"
            f"Candidate Moments: {json.dumps(catalogue.get('candidates', []))[:6000]}\n"
            f"Transcripts: {json.dumps(catalogue.get('transcripts_by_asset', {}))[:2500]}"
        )

        def _validate_semantic(parsed: CreativeDirectorGeminiOutput) -> None:
            for idx, seg in enumerate(parsed.segments):
                asset = source_assets.get(seg.asset_id)
                if asset is None or asset.content_type.startswith("audio/"):
                    raise ValidationError(
                        f"segments[{idx}].asset_id '{seg.asset_id}' is not a valid non-audio source asset."
                    )
                is_img = asset.content_type.startswith("image/")
                max_dur = float(asset.duration_seconds or 10.0)
                if not is_img and seg.source_end_sec > max_dur + 0.05:
                    raise ValidationError(
                        f"segments[{idx}].source_end_sec ({seg.source_end_sec}s) exceeds duration ({max_dur}s) of '{asset.original_filename}'."
                    )
            for idx, og in enumerate(parsed.overlay_graphics):
                if og.asset_id and og.asset_id not in source_assets:
                    raise ValidationError(
                        f"overlay_graphics[{idx}].asset_id '{og.asset_id}' does not belong to source assets."
                    )

        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )
        parsed, _ = run_gemini_structured_with_recovery(
            client=client,
            model_name=settings.GEMINI_MODEL,
            contents=[prompt],
            response_model=CreativeDirectorGeminiOutput,
            temperature=0.3,
            error_code="invalid_director_output",
            error_prefix="AI Creative Director returned invalid structured output",
            correlation_id=correlation_id or str(uuid.uuid4()),
            schema_version=CREATIVE_DIRECTOR_SCHEMA_VERSION,
            semantic_validator=_validate_semantic,
            max_attempts=2,
        )
        return parsed
