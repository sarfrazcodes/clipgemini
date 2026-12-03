from datetime import datetime, timezone
import json

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.schemas.editing_plan import (
    OUTPUT_PROFILES,
    EditingPlanDocument,
    EditingPlanGenerateRequest,
    EditingRecommendations,
    SubtitleStyleSpec,
    TimelineClipSpec,
)
from app.services.video.candidate_segments import CandidateSegment

logger = get_logger(__name__)


class _GeminiClipChoice(BaseModel):
    candidate_id: str
    source_start_sec: float = Field(ge=0.0)
    source_end_sec: float = Field(ge=0.0)
    selection_reason: str = Field(min_length=1)


class _GeminiRecommendations(BaseModel):
    pacing: str = "balanced"
    visual_progression: str = "narrative"
    storytelling_notes: str = ""
    opening_strategy: str = ""
    ending_strategy: str = ""


class _GeminiPlanDraft(BaseModel):
    plan_summary: str = Field(min_length=1)
    storytelling_approach: str = Field(min_length=1)
    recommendations: _GeminiRecommendations = Field(default_factory=_GeminiRecommendations)
    selected_clips: list[_GeminiClipChoice] = Field(min_length=1)


class EditingPlanGenerator:
    """Generates a validated EditingPlanDocument from candidate segments using Gemini."""

    def generate_plan(
        self,
        *,
        project_id: str,
        project_name: str,
        project_description: str | None,
        request: EditingPlanGenerateRequest,
        candidates: list[CandidateSegment],
        revision_number: int,
    ) -> tuple[EditingPlanDocument, str]:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to generate editing plans.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        if not candidates:
            raise ValidationError(
                "No eligible candidate segments found from analyzed videos."
            )

        model_name = settings.GEMINI_MODEL
        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        candidate_manifest = [
            {
                "candidate_id": c.candidate_id,
                "asset_id": c.asset_id,
                "filename": c.original_filename,
                "source_type": c.source_type,
                "start_time": c.start_time,
                "end_time": c.end_time,
                "duration": c.duration,
                "description": c.description,
                "visual_importance_score": c.visual_importance_score,
                "activities": c.activities,
                "shot_type": c.shot_type,
            }
            for c in candidates
        ]

        prompt_text = (
            "You are an expert video editor planning a cut from pre-analyzed candidate segments.\n"
            f"Project: {project_name} ({project_description or 'No description'})\n"
            f"User instruction: {request.prompt}\n"
            f"Editing style: {request.editing_style}\n"
            f"Target aspect ratio: {request.aspect_ratio}\n"
            f"Target duration: {request.target_duration_seconds:.1f}s\n"
            f"Available candidate segments: {json.dumps(candidate_manifest)}\n\n"
            "Rules:\n"
            "1. Select clips ONLY using exact candidate_id values from Available candidate segments.\n"
            "2. Do NOT duplicate candidate_id values just to reach target duration.\n"
            "3. For each selected clip, source_start_sec and source_end_sec MUST lie within that "
            "candidate's [start_time, end_time] interval with source_end_sec > source_start_sec.\n"
            "4. Order selected_clips to build a strong opening, coherent visual progression, and clean ending.\n"
            "5. Provide a concise selection_reason for every clip and creative recommendations."
        )

        last_error: Exception | None = None
        response = None
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[prompt_text],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_GeminiPlanDraft,
                        temperature=0.2,
                    ),
                )
                break
            except genai_errors.APIError as exc:
                last_error = exc
                logger.warning(
                    "Gemini planning error on attempt %d (status=%s): %s",
                    attempt + 1,
                    getattr(exc, "code", "unknown"),
                    exc,
                )
                if getattr(exc, "code", 500) in (400, 401, 403, 404):
                    break
            except Exception as exc:
                last_error = exc
                logger.warning("Unexpected Gemini planning error on attempt %d: %s", attempt + 1, exc)

        if response is None:
            raise AppException(
                f"Gemini plan generation failed: {last_error}",
                status_code=502,
                error_code="gemini_api_error",
            )

        usage = getattr(response, "usage_metadata", None)
        if usage is not None:
            logger.info(
                "Gemini plan usage | model=%s | prompt_tokens=%s | candidates_tokens=%s | total_tokens=%s",
                model_name,
                getattr(usage, "prompt_token_count", None),
                getattr(usage, "candidates_token_count", None),
                getattr(usage, "total_token_count", None),
            )

        raw_text = getattr(response, "text", None) or ""
        try:
            draft = _GeminiPlanDraft.model_validate_json(raw_text)
        except Exception as exc:
            logger.warning("Malformed Gemini plan JSON: %s", exc)
            raise AppException(
                "Gemini returned an invalid editing plan structure.",
                status_code=502,
                error_code="invalid_gemini_response",
            ) from exc

        doc = self.validate_and_build_document(
            draft=draft,
            project_id=project_id,
            request=request,
            candidates=candidates,
            revision_number=revision_number,
        )
        return doc, model_name

    @staticmethod
    def validate_and_build_document(
        *,
        draft: _GeminiPlanDraft,
        project_id: str,
        request: EditingPlanGenerateRequest,
        candidates: list[CandidateSegment],
        revision_number: int,
    ) -> EditingPlanDocument:
        """Strictly validate AI clip selections against known candidates and compute durations."""
        candidate_by_id = {c.candidate_id: c for c in candidates}
        seen_candidate_ids: set[str] = set()
        validated_clips: list[TimelineClipSpec] = []
        running_timeline_sec = 0.0

        for idx, choice in enumerate(draft.selected_clips):
            cand = candidate_by_id.get(choice.candidate_id)
            if cand is None:
                raise ValidationError(
                    f"AI selected unknown candidate_id '{choice.candidate_id}'."
                )
            if choice.candidate_id in seen_candidate_ids:
                raise ValidationError(
                    f"AI duplicated candidate_id '{choice.candidate_id}'."
                )
            seen_candidate_ids.add(choice.candidate_id)

            start_sec = round(choice.source_start_sec, 3)
            end_sec = round(choice.source_end_sec, 3)
            tolerance = 0.01

            if start_sec < cand.start_time - tolerance or end_sec > cand.end_time + tolerance:
                raise ValidationError(
                    f"Clip timestamps ({start_sec}s-{end_sec}s) fall outside candidate "
                    f"'{cand.candidate_id}' bounds ({cand.start_time}s-{cand.end_time}s)."
                )
            if start_sec < 0.0 or end_sec > cand.asset_duration_seconds + tolerance:
                raise ValidationError(
                    f"Clip timestamps ({start_sec}s-{end_sec}s) exceed asset duration "
                    f"({cand.asset_duration_seconds}s)."
                )
            if end_sec <= start_sec:
                raise ValidationError(
                    f"Clip '{cand.candidate_id}' has invalid duration (end <= start)."
                )

            clip_dur = round(end_sec - start_sec, 3)
            validated_clips.append(
                TimelineClipSpec(
                    sequence_index=idx,
                    candidate_id=cand.candidate_id,
                    asset_id=cand.asset_id,
                    original_filename=cand.original_filename,
                    source_start_sec=max(0.0, start_sec),
                    source_end_sec=min(end_sec, cand.asset_duration_seconds),
                    clip_duration_seconds=clip_dur,
                    timeline_start_sec=round(running_timeline_sec, 3),
                    playback_speed=1.0,
                    selection_reason=choice.selection_reason.strip(),
                    transition_after="cut",
                )
            )
            running_timeline_sec = round(running_timeline_sec + clip_dur, 3)

        estimated_duration = round(running_timeline_sec, 3)
        insufficient_notice: str | None = None
        if estimated_duration < request.target_duration_seconds * 0.85:
            insufficient_notice = (
                f"Available analyzed footage produced {estimated_duration:.1f}s of content, "
                f"which is shorter than the {request.target_duration_seconds:.1f}s target."
            )

        width, height = OUTPUT_PROFILES[request.aspect_ratio]

        return EditingPlanDocument(
            schema_version="1.0",
            project_id=project_id,
            user_prompt=request.prompt,
            editing_style=request.editing_style,
            plan_summary=draft.plan_summary.strip(),
            storytelling_approach=draft.storytelling_approach.strip(),
            aspect_ratio=request.aspect_ratio,
            width=width,
            height=height,
            target_fps=30,
            target_duration_seconds=request.target_duration_seconds,
            estimated_duration_seconds=estimated_duration,
            insufficient_footage_notice=insufficient_notice,
            clips=validated_clips,
            recommendations=EditingRecommendations(
                pacing=draft.recommendations.pacing.strip(),
                visual_progression=draft.recommendations.visual_progression.strip(),
                storytelling_notes=draft.recommendations.storytelling_notes.strip(),
                opening_strategy=draft.recommendations.opening_strategy.strip(),
                ending_strategy=draft.recommendations.ending_strategy.strip(),
            ),
            subtitles=SubtitleStyleSpec(enabled=False),
            background_music=None,
            revision_number=revision_number,
            created_at=datetime.now(timezone.utc).isoformat(),
            generation_status="completed",
        )
