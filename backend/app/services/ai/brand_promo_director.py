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
from app.schemas.brand_promo import BrandPromoRequest, BrandPromoResponse
from app.schemas.editing_plan import (
    ALLOWED_MOTION_EFFECTS,
    ALLOWED_TRANSITION_TYPES,
    OUTPUT_PROFILES,
    AudioTrackSpec,
    CaptionItemSpec,
    ClipTransitionSpec,
    EditingPlanDocument,
    EditingPlanRead,
    EditingRecommendations,
    LogoOverlaySpec,
    MotionEffectType,
    MotionSpec,
    PromoTypographyPreset,
    StoryboardSceneSpec,
    SubtitleStyleSpec,
    TimelineClipSpec,
    TransitionType,
    VoiceoverTrackSpec,
)
from app.services.ai.brand_asset_analyzer import BrandAssetAnalyzer
from app.services.ai.project_context_builder import (
    ProjectContextBuilder,
    ProjectContextSnapshot,
)
from app.services.audio.beat_sync_service import BeatSynchronizationService
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageProvider
from app.services.transcription_service import get_latest_transcription

logger = get_logger(__name__)

_TYPOGRAPHY_STYLE_MAP: dict[PromoTypographyPreset, dict[str, Any]] = {
    "premium_tech": {
        "style_id": "bold",
        "text_color": "#F8FAFC",
        "highlight_color": "#38BDF8",
        "font_size": 52,
    },
    "minimal_modern": {
        "style_id": "minimal",
        "text_color": "#FFFFFF",
        "highlight_color": "#E2E8F0",
        "font_size": 44,
    },
    "cinematic": {
        "style_id": "classic",
        "text_color": "#F8FAFC",
        "highlight_color": "#FBBF24",
        "font_size": 48,
    },
    "energetic_startup": {
        "style_id": "pop",
        "text_color": "#FFFFFF",
        "highlight_color": "#FACC15",
        "font_size": 54,
    },
    "clean_corporate": {
        "style_id": "bold",
        "text_color": "#F1F5F9",
        "highlight_color": "#60A5FA",
        "font_size": 46,
    },
}


class _GeminiPromoScene(BaseModel):
    scene_id: str = Field(description="Unique scene identifier like scene_1.")
    purpose: str = Field(description="Narrative purpose: hook, problem, solution, feature, demo, or cta.")
    duration_seconds: float = Field(ge=1.0, le=30.0)
    asset_id: str = Field(description="Exact existing asset_id from the project catalogue.")
    source_start_sec: float = Field(default=0.0, ge=0.0)
    source_end_sec: float = Field(default=4.0, ge=0.2)
    visual_composition: str = ""
    on_screen_text: str = Field(default="", description="Concise factual headline or callout.")
    text_role: Literal[
        "caption",
        "headline",
        "supporting",
        "feature_title",
        "benefit_callout",
        "brand_name",
        "cta",
        "website_url",
    ] = "headline"
    voiceover_cue: str = ""
    motion_effect: Literal[
        "static_hold",
        "zoom_in",
        "zoom_out",
        "pan_left",
        "pan_right",
        "pan_up",
        "pan_down",
        "ken_burns",
        "zoom_punch",
        "logo_reveal",
        "screenshot_feature_zoom",
    ] = "zoom_in"
    focus_x: float = Field(default=0.5, ge=0.1, le=0.9)
    focus_y: float = Field(default=0.5, ge=0.1, le=0.9)
    transition_type: Literal[
        "cut",
        "cross_dissolve",
        "fade_through_black",
        "wipe_left",
    ] = "cross_dissolve"
    transition_duration_seconds: float = Field(default=0.4, ge=0.0, le=1.5)
    cta_strategy: str = ""


class _GeminiBrandPromoStoryboard(BaseModel):
    plan_summary: str = Field(min_length=1)
    storytelling_approach: str = Field(min_length=1)
    opening_strategy: str = ""
    ending_strategy: str = ""
    scenes: list[_GeminiPromoScene] = Field(min_length=1)


class BrandPromoDirector:
    """
    Intelligent Brand Promo Director:
    Understands brand/product assets, curates a relevant subset, builds an adaptive
    promotional storyboard, and compiles it onto the canonical EditingPlanDocument.
    """

    def __init__(
        self,
        asset_analyzer: BrandAssetAnalyzer | None = None,
        music_service: MusicAnalysisService | None = None,
        beat_sync_service: BeatSynchronizationService | None = None,
    ) -> None:
        self.asset_analyzer = asset_analyzer or BrandAssetAnalyzer()
        self.music_service = music_service or MusicAnalysisService()
        self.beat_sync_service = beat_sync_service or BeatSynchronizationService()

    def generate_brand_promo(
        self,
        *,
        db: Session,
        project_id: str,
        request: BrandPromoRequest,
        storage: StorageProvider,
    ) -> BrandPromoResponse:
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
                "Upload at least one image, screenshot, or video before generating a Brand Promo."
            )

        context_snapshot = ProjectContextBuilder().build_context(db, project_id)
        product_ctx_str = json.dumps(context_snapshot.creative_brief)

        # 1. Analyze image/brand assets in bounded thumbnail batches (cached)
        image_insights = self.asset_analyzer.analyze_image_assets(
            db=db,
            project_id=project_id,
            assets=visual_assets,
            storage=storage,
            product_context=product_ctx_str,
        )

        # 2. Reuse completed VideoAnalysis for video/screen-recording assets
        video_insights: dict[str, dict[str, Any]] = {}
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
            if va and va.analysis_json:
                video_insights[a.id] = va.analysis_json

        # 3. Soundtrack & Voiceover setup
        soundtrack_asset: MediaAsset | None = None
        music_analysis: MusicAnalysis | None = None
        if request.soundtrack_asset_id:
            soundtrack_asset = assets_by_id.get(request.soundtrack_asset_id)
            if soundtrack_asset is None:
                raise NotFoundError("Selected soundtrack asset not found in project.")
            music_analysis = self.music_service.analyze_asset(db, soundtrack_asset, storage)

        voiceover_asset: MediaAsset | None = None
        voiceover_transcript_excerpt = ""
        if request.voiceover_asset_id:
            voiceover_asset = assets_by_id.get(request.voiceover_asset_id)
            if voiceover_asset is None:
                raise NotFoundError("Selected voiceover asset not found in project.")
            tr = get_latest_transcription(db, voiceover_asset.id)
            if tr and tr.status == TranscriptionStatus.COMPLETED.value:
                voiceover_transcript_excerpt = (tr.full_text or "")[:1200]

        logo_asset = (
            assets_by_id.get(request.logo_asset_id)
            if request.logo_asset_id
            else next((a for a in all_assets if a.asset_role == "brand_logo"), None)
        )

        # 4. Call Gemini Brand Promo Director
        storyboard_resp = self._call_gemini_storyboard(
            request=request,
            context_snapshot=context_snapshot,
            visual_assets=visual_assets,
            image_insights=image_insights,
            video_insights=video_insights,
            music_analysis=music_analysis,
            voiceover_transcript=voiceover_transcript_excerpt,
        )

        # 5. Validate & compile storyboard scenes into canonical EditingPlanDocument
        raw_clips: list[TimelineClipSpec] = []
        storyboard_specs: list[StoryboardSceneSpec] = []
        used_asset_ids: set[str] = set()

        for idx, sc in enumerate(storyboard_resp.scenes):
            asset = assets_by_id.get(sc.asset_id)
            if asset is None:
                raise ValidationError(
                    f"Brand Promo storyboard referenced unknown asset_id '{sc.asset_id}'."
                )
            if asset.content_type.startswith("audio/"):
                raise ValidationError(
                    f"Audio asset '{asset.original_filename}' cannot be placed as a visual scene."
                )

            is_image = asset.content_type.startswith("image/")
            is_screenshot = (
                "screenshot" in (asset.asset_role or "")
                or bool(image_insights.get(asset.id, {}).get("is_screenshot"))
            )
            max_dur = 30.0 if is_image else float(asset.duration_seconds or sc.duration_seconds or 4.0)

            if is_image:
                s_start = 0.0
                s_end = round(max(1.0, min(sc.duration_seconds, 12.0)), 3)
            else:
                s_start = round(max(0.0, min(sc.source_start_sec, max(0.0, max_dur - 0.5))), 3)
                desired_end = sc.source_end_sec if sc.source_end_sec > s_start + 0.3 else s_start + sc.duration_seconds
                s_end = round(min(max_dur, max(s_start + 0.5, desired_end)), 3)

            motion_eff: MotionEffectType = (
                sc.motion_effect
                if sc.motion_effect in ALLOWED_MOTION_EFFECTS
                else ("screenshot_feature_zoom" if is_screenshot else "zoom_in")
            )
            trans_type: TransitionType = (
                sc.transition_type
                if sc.transition_type in ALLOWED_TRANSITION_TYPES
                else "cut"
            )
            trans_dur = (
                round(max(0.0, min(1.2, sc.transition_duration_seconds)), 3)
                if trans_type != "cut"
                else 0.0
            )

            used_asset_ids.add(asset.id)
            raw_clips.append(
                TimelineClipSpec(
                    id=str(uuid.uuid4()),
                    sequence_index=idx,
                    candidate_id=sc.scene_id,
                    asset_id=asset.id,
                    original_filename=asset.original_filename,
                    item_type="image" if is_image else "video",
                    track_type="V1",
                    source_start_sec=s_start,
                    source_end_sec=s_end,
                    playback_speed=1.0,
                    selection_reason=sc.purpose,
                    transition_after="cut",
                    transition=ClipTransitionSpec(
                        type=trans_type,
                        duration_seconds=trans_dur,
                        transition_alignment="beat" if music_analysis else "center",
                        enabled=trans_type != "cut" and trans_dur > 0,
                    ),
                    volume=0.0 if request.mute_original_audio else 1.0,
                    muted=request.mute_original_audio,
                    enabled=True,
                    fit_mode="contain" if is_screenshot else "cover",
                    is_screenshot=is_screenshot,
                    motion=MotionSpec(
                        effect=motion_eff,
                        intensity=request.animation_intensity,
                        focus_x=sc.focus_x,
                        focus_y=sc.focus_y,
                    ),
                )
            )
            storyboard_specs.append(
                StoryboardSceneSpec(
                    scene_id=sc.scene_id,
                    purpose=sc.purpose,
                    duration_seconds=round(s_end - s_start, 3),
                    asset_ids=[asset.id],
                    asset_roles=[asset.asset_role or "other"],
                    visual_composition=sc.visual_composition,
                    on_screen_text=sc.on_screen_text,
                    voiceover_cue=sc.voiceover_cue,
                    motion_effect=motion_eff,
                    transition=trans_type,
                    cta_strategy=sc.cta_strategy,
                )
            )

        asset_durations = {
            a.id: (30.0 if a.content_type.startswith("image/") else float(a.duration_seconds or 10.0))
            for a in visual_assets
        }
        sync_result = self.beat_sync_service.synchronize(
            clips=raw_clips,
            asset_durations=asset_durations,
            music_analysis=music_analysis,
            target_duration_seconds=request.target_duration_seconds,
            enabled=bool(music_analysis and music_analysis.is_reliable),
            strength="balanced",
            editing_style=request.editing_style,
            transition_intensity=request.transition_intensity,
        )

        # 6. Build Promotional Typography Text Overlays aligned to final clip timings
        typo = _TYPOGRAPHY_STYLE_MAP[request.typography_preset]
        captions: list[CaptionItemSpec] = []
        for idx, clip in enumerate(sync_result.clips):
            if idx >= len(storyboard_specs):
                break
            txt = storyboard_specs[idx].on_screen_text.strip()
            if not txt:
                continue
            role = storyboard_resp.scenes[idx].text_role
            pos_y = 82.0 if role in ("cta", "website_url") else (50.0 if role == "headline" and clip.item_type == "image" else 18.0)
            captions.append(
                CaptionItemSpec(
                    caption_id=f"promo_txt_{idx}",
                    text=txt,
                    start_time=round(clip.timeline_start_sec + 0.1, 3),
                    end_time=round(
                        clip.timeline_start_sec + max(0.5, clip.clip_duration_seconds - 0.1),
                        3,
                    ),
                    style_id=typo["style_id"],
                    position="bottom" if pos_y > 70 else ("center" if 35 <= pos_y <= 65 else "top"),
                    position_x=50.0,
                    position_y=pos_y,
                    font_size=typo["font_size"],
                    text_color=typo["text_color"],
                    highlight_color=typo["highlight_color"],
                    text_role=role,
                )
            )

        # 7. Persist new immutable EditingPlan revision
        width, height = OUTPUT_PROFILES.get(request.aspect_ratio, (1920, 1080))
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
                original_audio_volume=1.0,
                mute_original_audio=request.mute_original_audio,
                preserve_speech=True,
                duck_under_speech=request.duck_music_under_voiceover,
                fade_in_seconds=0.5,
                fade_out_seconds=1.0,
            )
            if soundtrack_asset is not None
            else None
        )
        vo_spec = (
            VoiceoverTrackSpec(
                asset_id=voiceover_asset.id,
                volume=request.voiceover_volume,
                duck_music_under_voiceover=request.duck_music_under_voiceover,
            )
            if voiceover_asset is not None
            else None
        )
        logo_spec = (
            LogoOverlaySpec(asset_id=logo_asset.id)
            if logo_asset is not None
            else None
        )

        plan_doc = EditingPlanDocument(
            project_id=project.id,
            user_prompt=request.prompt,
            editing_style=request.editing_style,
            plan_summary=storyboard_resp.plan_summary,
            storytelling_approach=storyboard_resp.storytelling_approach,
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
                style_id=typo["style_id"],
                typography_preset=request.typography_preset,
            ),
            background_music=bg_music,
            voiceover=vo_spec,
            logo_overlay=logo_spec,
            storyboard=storyboard_specs,
            beat_sync=sync_result.beat_sync,
            transition_intensity=request.transition_intensity,
            recommendations=EditingRecommendations(
                pacing=request.editing_style,
                opening_strategy=storyboard_resp.opening_strategy,
                ending_strategy=storyboard_resp.ending_strategy,
                storytelling_notes=storyboard_resp.storytelling_approach,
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
            summary=storyboard_resp.plan_summary,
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
        return BrandPromoResponse(
            plan=plan_read,
            selected_asset_count=len(used_asset_ids),
            storyboard_scene_count=len(storyboard_specs),
            notices=notices,
        )

    def _call_gemini_storyboard(
        self,
        *,
        request: BrandPromoRequest,
        context_snapshot: ProjectContextSnapshot,
        visual_assets: list[MediaAsset],
        image_insights: dict[str, dict[str, Any]],
        video_insights: dict[str, dict[str, Any]],
        music_analysis: MusicAnalysis | None,
        voiceover_transcript: str,
    ) -> _GeminiBrandPromoStoryboard:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to run Brand Promo Director.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        # Bounded curated asset summary (up to 40 role-prioritized assets)
        sorted_assets = sorted(
            visual_assets,
            key=lambda a: 0 if (a.asset_role and a.asset_role != "other") else 1,
        )[:40]
        catalogue = []
        for a in sorted_assets:
            catalogue.append(
                {
                    "asset_id": a.id,
                    "filename": a.original_filename,
                    "media_type": "image" if a.content_type.startswith("image/") else "video",
                    "asset_role": a.asset_role or "other",
                    "duration_seconds": a.duration_seconds,
                    "image_insight": image_insights.get(a.id),
                    "video_summary": (video_insights.get(a.id) or {}).get("summary"),
                }
            )

        prompt = (
            f"{context_snapshot.system_instruction}\n"
            f"Promo Goal: {request.prompt}\n"
            f"Style: {request.editing_style} | Target Duration: {request.target_duration_seconds}s | Aspect Ratio: {request.aspect_ratio}\n"
            f"Creative Brief: {json.dumps(context_snapshot.creative_brief)}\n"
            f"Voiceover Transcript: {voiceover_transcript or 'None'}\n"
            f"Music BPM: {music_analysis.estimated_bpm if music_analysis else 'None'}\n"
            f"Available Assets (curated): {json.dumps(catalogue)}\n\n"
            "Rules:\n"
            "1. Curate ONLY the most relevant subset of asset_id values (do not dump all assets indiscriminately).\n"
            "2. NEVER invent product claims, statistics, customer testimonials, or unverified features.\n"
            "3. Use brand_logo for opening/closing, dashboard/website screenshots with screenshot_feature_zoom or pan_up/pan_down, and screen recordings/videos for demos.\n"
            "4. Choose transitions contextually from: cut, cross_dissolve, fade_through_black, wipe_left."
        )

        try:
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_GeminiBrandPromoStoryboard,
                    temperature=0.25,
                ),
            )
            return _GeminiBrandPromoStoryboard.model_validate_json(response.text or "")
        except genai_errors.APIError as exc:
            raise AppException(
                f"Brand Promo Gemini error: {exc}",
                status_code=502,
                error_code="gemini_api_error",
            ) from exc
        except Exception as exc:
            raise AppException(
                f"Brand Promo Director returned invalid output: {exc}",
                status_code=502,
                error_code="invalid_storyboard_output",
            ) from exc
