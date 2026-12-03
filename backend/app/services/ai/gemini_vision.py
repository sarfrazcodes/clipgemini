import json
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.schemas.video_analysis import (
    InterestingMoment,
    Scene,
    VideoAnalysisDocument,
)
from app.services.video.frame_extractor import ExtractedFrame
from app.services.video.scene_detector import DetectedScene

logger = get_logger(__name__)


class _GeminiSceneDescription(BaseModel):
    scene_index: int
    description: str
    visible_elements: list[str] = Field(default_factory=list)
    activities: list[str] = Field(default_factory=list)
    shot_type: str = "medium"


class _GeminiInterestingMoment(BaseModel):
    scene_index: int = 0
    start_frame_index: int = Field(ge=0)
    end_frame_index: int = Field(ge=0)
    representative_frame_index: int = Field(ge=0)
    description: str
    visual_importance_score: float = Field(ge=0.0, le=1.0)
    reason: str


class _GeminiRawAnalysis(BaseModel):
    summary: str
    environment: str = "unknown"
    visual_style: str = "natural"
    activities: list[str] = Field(default_factory=list)
    objects: list[str] = Field(default_factory=list)
    people_present: bool = False
    camera_observations: str = "static"
    mood: str = "neutral"
    scene_descriptions: list[_GeminiSceneDescription] = Field(default_factory=list)
    interesting_moments: list[_GeminiInterestingMoment] = Field(default_factory=list)


class GeminiVisionAnalyzer:
    """Analyses extracted video frames using the official Google GenAI SDK."""

    def analyze_frames(
        self,
        frames: list[ExtractedFrame],
        scenes: list[DetectedScene],
        duration_seconds: float,
    ) -> tuple[VideoAnalysisDocument, str]:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to run AI analysis.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        if not frames:
            raise AppException(
                "No extracted frames provided for Gemini analysis.",
                status_code=422,
                error_code="no_frames_available",
            )

        model_name = settings.GEMINI_MODEL
        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        ordered_frames = sorted(frames, key=lambda f: f.timestamp_sec)
        scene_manifest = [
            {
                "scene_index": s.scene_index,
                "start_time": s.start_time,
                "end_time": s.end_time,
                "representative_frame_timestamp": s.representative_frame_timestamp,
            }
            for s in scenes
        ]
        frame_manifest = [
            {
                "frame_index": idx,
                "timestamp_sec": f.timestamp_sec,
                "scene_index": f.scene_index,
            }
            for idx, f in enumerate(ordered_frames)
        ]

        prompt_text = (
            "You are a video analysis engine. Inspect the chronologically ordered representative "
            "video frames and describe only what is visually observable. Do not invent timestamps "
            "or audio details.\n"
            f"Video duration: {duration_seconds:.2f}s.\n"
            f"Detected scenes: {json.dumps(scene_manifest)}\n"
            f"Chronological frames: {json.dumps(frame_manifest)}\n"
            "Instructions:\n"
            "1. For each scene_index in Detected scenes, provide description, visible_elements, "
            "activities, and shot_type.\n"
            "2. Identify up to 4 distinct visually interesting_moments. Even within a single "
            "continuous scene, distinguish separate visual events or actions across the "
            "chronological frames. For each moment, set start_frame_index, end_frame_index, and "
            "representative_frame_index using the exact frame_index values from Chronological frames "
            "where that specific event is visible (do NOT span all frames unless the entire video is "
            "one uniform action). Rank selectively using visual_importance_score (0.0 to 1.0) based "
            "on visual activity, distinctiveness, action intensity, and short-form edit suitability."
        )

        contents: list[Any] = [prompt_text]
        for idx, frame in enumerate(ordered_frames):
            contents.append(
                f"frame_index={idx} (scene_index={frame.scene_index}, t={frame.timestamp_sec:.2f}s):"
            )
            contents.append(
                types.Part.from_bytes(
                    data=frame.file_path.read_bytes(),
                    mime_type="image/jpeg",
                )
            )

        last_error: Exception | None = None
        response = None
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_GeminiRawAnalysis,
                        temperature=0.2,
                    ),
                )
                break
            except genai_errors.APIError as exc:
                last_error = exc
                logger.warning(
                    "Gemini API error on attempt %d (status=%s): %s",
                    attempt + 1,
                    getattr(exc, "code", "unknown"),
                    exc,
                )
                if getattr(exc, "code", 500) in (400, 401, 403, 404):
                    break
            except Exception as exc:
                last_error = exc
                logger.warning("Unexpected Gemini client error on attempt %d: %s", attempt + 1, exc)

        if response is None:
            raise AppException(
                f"Gemini analysis failed: {last_error}",
                status_code=502,
                error_code="gemini_api_error",
            )

        usage = getattr(response, "usage_metadata", None)
        if usage is not None:
            logger.info(
                "Gemini usage | model=%s | prompt_tokens=%s | candidates_tokens=%s | total_tokens=%s",
                model_name,
                getattr(usage, "prompt_token_count", None),
                getattr(usage, "candidates_token_count", None),
                getattr(usage, "total_token_count", None),
            )

        raw_text = getattr(response, "text", None) or ""
        try:
            parsed = _GeminiRawAnalysis.model_validate_json(raw_text)
        except Exception as exc:
            logger.warning("Malformed Gemini JSON response: %s", exc)
            raise AppException(
                "Gemini returned an invalid structured analysis response.",
                status_code=502,
                error_code="invalid_gemini_response",
            ) from exc

        doc = self._merge_with_deterministic_scenes(
            parsed, scenes, ordered_frames, duration_seconds
        )
        return doc, model_name

    @staticmethod
    def _estimate_moment_interval(
        frames: list[ExtractedFrame],
        start_idx: int,
        end_idx: int,
        rep_idx: int,
        duration_seconds: float,
    ) -> tuple[float, float, float]:
        """Estimate [start_time, end_time] and representative_timestamp from sampled frames."""
        max_idx = len(frames) - 1
        s_idx = max(0, min(start_idx, max_idx))
        e_idx = max(s_idx, min(end_idx, max_idx))
        r_idx = max(s_idx, min(rep_idx, e_idx))

        if s_idx == 0:
            start_t = 0.0
        else:
            start_t = (frames[s_idx - 1].timestamp_sec + frames[s_idx].timestamp_sec) / 2.0

        if e_idx == max_idx:
            end_t = duration_seconds
        else:
            end_t = (frames[e_idx].timestamp_sec + frames[e_idx + 1].timestamp_sec) / 2.0

        start_t = round(max(0.0, min(start_t, duration_seconds)), 3)
        end_t = round(max(start_t + 0.1, min(end_t, duration_seconds)), 3)
        if end_t > duration_seconds:
            end_t = round(duration_seconds, 3)
            start_t = round(max(0.0, min(start_t, end_t - 0.1)), 3)

        rep_t = round(min(max(frames[r_idx].timestamp_sec, start_t), end_t), 3)
        return start_t, end_t, rep_t

    @staticmethod
    def _deduplicate_and_rank_moments(
        candidates: list[InterestingMoment],
        max_moments: int = 5,
    ) -> list[InterestingMoment]:
        """Rank moments by importance score and remove duplicates or heavy overlaps."""
        ranked = sorted(
            candidates,
            key=lambda m: (m.visual_importance_score, -(m.end_time - m.start_time)),
            reverse=True,
        )

        accepted: list[InterestingMoment] = []
        seen_descriptions: set[str] = set()

        for candidate in ranked:
            norm_desc = candidate.description.strip().lower()
            if norm_desc in seen_descriptions:
                continue

            is_duplicate_or_heavy_overlap = False
            cand_len = candidate.end_time - candidate.start_time
            for existing in accepted:
                if (
                    abs(existing.start_time - candidate.start_time) < 0.2
                    and abs(existing.end_time - candidate.end_time) < 0.2
                ):
                    is_duplicate_or_heavy_overlap = True
                    break

                overlap = min(existing.end_time, candidate.end_time) - max(
                    existing.start_time, candidate.start_time
                )
                if overlap > 0:
                    shorter = min(cand_len, existing.end_time - existing.start_time)
                    if shorter > 0 and (overlap / shorter) > 0.6:
                        is_duplicate_or_heavy_overlap = True
                        break

            if is_duplicate_or_heavy_overlap:
                continue

            seen_descriptions.add(norm_desc)
            accepted.append(candidate)
            if len(accepted) >= max_moments:
                break

        return accepted

    @classmethod
    def _merge_with_deterministic_scenes(
        cls,
        parsed: _GeminiRawAnalysis,
        scenes: list[DetectedScene],
        frames: list[ExtractedFrame],
        duration_seconds: float,
    ) -> VideoAnalysisDocument:
        desc_by_idx = {item.scene_index: item for item in parsed.scene_descriptions}

        validated_scenes: list[Scene] = []
        for s in scenes:
            ai_scene = desc_by_idx.get(s.scene_index)
            validated_scenes.append(
                Scene(
                    scene_index=s.scene_index,
                    start_time=s.start_time,
                    end_time=s.end_time,
                    representative_frame_timestamp=s.representative_frame_timestamp,
                    description=(ai_scene.description if ai_scene else parsed.summary).strip(),
                    visible_elements=ai_scene.visible_elements if ai_scene else [],
                    activities=ai_scene.activities if ai_scene else [],
                    shot_type=ai_scene.shot_type if ai_scene else "medium",
                )
            )

        raw_moments: list[InterestingMoment] = []
        for moment in parsed.interesting_moments:
            start_t, end_t, rep_t = cls._estimate_moment_interval(
                frames=frames,
                start_idx=moment.start_frame_index,
                end_idx=moment.end_frame_index,
                rep_idx=moment.representative_frame_index,
                duration_seconds=duration_seconds,
            )
            if end_t <= start_t or end_t > duration_seconds:
                continue
            raw_moments.append(
                InterestingMoment(
                    start_time=start_t,
                    end_time=end_t,
                    representative_timestamp=rep_t,
                    description=moment.description.strip(),
                    visual_importance_score=moment.visual_importance_score,
                    reason=moment.reason.strip(),
                )
            )

        validated_moments = cls._deduplicate_and_rank_moments(raw_moments)

        return VideoAnalysisDocument(
            summary=parsed.summary.strip(),
            environment=parsed.environment.strip(),
            visual_style=parsed.visual_style.strip(),
            activities=parsed.activities,
            objects=parsed.objects,
            people_present=parsed.people_present,
            camera_observations=parsed.camera_observations.strip(),
            mood=parsed.mood.strip(),
            scenes=validated_scenes,
            interesting_moments=validated_moments,
        )
