from typing import Any, Literal
from pydantic import BaseModel, Field

from app.models.media_asset import MediaAsset
from app.models.video_analysis import VideoAnalysis


class CandidateSegment(BaseModel):
    """Eligible, validated source video segment derived from completed analysis."""

    candidate_id: str
    asset_id: str
    original_video_id: str = ""
    original_filename: str
    source_role: str = "raw_footage"
    asset_duration_seconds: float = Field(gt=0.0)
    source_type: Literal["interesting_moment", "scene"]
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    duration: float = Field(gt=0.0)
    description: str
    visual_importance_score: float = Field(ge=0.0, le=1.0)
    visual_characteristics: list[str] = Field(default_factory=list)
    activities: list[str] = Field(default_factory=list)
    dialogue_references: list[str] = Field(default_factory=list)
    audio_characteristics: dict[str, Any] = Field(default_factory=dict)
    content_category: str = "story"
    quality_assessment: str = "good"
    ai_relevance_score: float = Field(default=0.7, ge=0.0, le=1.0)
    confidence_score: float = Field(default=0.8, ge=0.0, le=1.0)
    scene_index: int | None = None
    shot_type: str = "medium"


def _dialogue_snippets_for_window(
    words_or_segments: list[dict[str, Any]] | None,
    start_t: float,
    end_t: float,
) -> list[str]:
    if not words_or_segments:
        return []
    matched: list[str] = []
    for tok in words_or_segments:
        s = float(tok.get("start", tok.get("start_time", -1.0)))
        e = float(tok.get("end", tok.get("end_time", -1.0)))
        if e >= start_t and s <= end_t:
            w = str(tok.get("text") or "").strip()
            if w:
                matched.append(w)
    if not matched:
        return []
    return [" ".join(matched[:40])]


class CandidateSegmentService:
    """Constructs unified, validated candidate segments across all analyzed source videos."""

    def build_candidates(
        self,
        assets_with_analyses: list[tuple[MediaAsset, VideoAnalysis]],
        transcripts_by_asset: dict[str, dict[str, Any]] | None = None,
    ) -> list[CandidateSegment]:
        candidates: list[CandidateSegment] = []
        tx_map = transcripts_by_asset or {}

        for asset_idx, (asset, analysis) in enumerate(assets_with_analyses):
            # Reference reels must NEVER enter source candidate selection automatically
            if (asset.asset_role or "other") == "reference_reel":
                continue

            asset_duration = asset.duration_seconds or 0.0
            if asset_duration <= 0.0:
                continue

            payload = analysis.analysis_json or {}
            moments = payload.get("interesting_moments") or []
            scenes = payload.get("scenes") or []
            env = payload.get("environment") or ""
            style = payload.get("visual_style") or ""
            global_activities = payload.get("activities") or []

            tx_info = tx_map.get(asset.id) or {}
            tx_words = tx_info.get("words") or []
            has_audio = bool(asset.audio_codec)
            res_pixels = (asset.width or 0) * (asset.height or 0)
            quality_label = "high" if res_pixels >= 1920 * 1080 else ("standard" if res_pixels > 0 else "unknown")

            asset_candidates_count = 0

            # 1. Prioritize interesting moments when available
            for m_idx, moment in enumerate(moments):
                start_t = float(moment.get("start_time", 0.0))
                end_t = float(moment.get("end_time", 0.0))
                if not (0.0 <= start_t < end_t <= asset_duration + 0.01):
                    continue
                end_t = min(end_t, asset_duration)
                dur = round(end_t - start_t, 3)
                if dur <= 0.05:
                    continue

                importance = float(moment.get("visual_importance_score", 0.7))
                dlg_refs = _dialogue_snippets_for_window(tx_words, start_t, end_t)
                category = "dialogue" if dlg_refs else ("b_roll" if asset.asset_role == "b_roll" else "highlight")

                candidates.append(
                    CandidateSegment(
                        candidate_id=f"cand_{asset_idx}_m{m_idx}",
                        asset_id=asset.id,
                        original_video_id=asset.id,
                        original_filename=asset.original_filename,
                        source_role=asset.asset_role or "raw_footage",
                        asset_duration_seconds=asset_duration,
                        source_type="interesting_moment",
                        start_time=round(start_t, 3),
                        end_time=round(end_t, 3),
                        duration=dur,
                        description=str(moment.get("description") or "Interesting moment"),
                        visual_importance_score=importance,
                        visual_characteristics=[v for v in (env, style) if v],
                        activities=list(global_activities),
                        dialogue_references=dlg_refs,
                        audio_characteristics={
                            "has_audio": has_audio,
                            "has_speech": bool(dlg_refs),
                            "audio_codec": asset.audio_codec,
                        },
                        content_category=category,
                        quality_assessment=quality_label,
                        ai_relevance_score=round(min(1.0, importance * (1.1 if dlg_refs else 1.0)), 3),
                        confidence_score=0.88,
                        shot_type="highlight",
                    )
                )
                asset_candidates_count += 1

            # 2. Add scenes as fallback (when no interesting moments)
            if asset_candidates_count == 0:
                for s_idx, scene in enumerate(scenes):
                    start_t = float(scene.get("start_time", 0.0))
                    end_t = float(scene.get("end_time", 0.0))
                    if not (0.0 <= start_t < end_t <= asset_duration + 0.01):
                        continue
                    end_t = min(end_t, asset_duration)
                    dur = round(end_t - start_t, 3)
                    if dur <= 0.05:
                        continue

                    dlg_refs = _dialogue_snippets_for_window(tx_words, start_t, end_t)
                    category = "dialogue" if dlg_refs else ("b_roll" if asset.asset_role == "b_roll" else "scene")
                    candidates.append(
                        CandidateSegment(
                            candidate_id=f"cand_{asset_idx}_s{s_idx}",
                            asset_id=asset.id,
                            original_video_id=asset.id,
                            original_filename=asset.original_filename,
                            source_role=asset.asset_role or "raw_footage",
                            asset_duration_seconds=asset_duration,
                            source_type="scene",
                            start_time=round(start_t, 3),
                            end_time=round(end_t, 3),
                            duration=dur,
                            description=str(scene.get("description") or f"Scene {s_idx + 1}"),
                            visual_importance_score=0.55 if dlg_refs else 0.5,
                            visual_characteristics=list(scene.get("visible_elements") or []),
                            activities=list(scene.get("activities") or []),
                            dialogue_references=dlg_refs,
                            audio_characteristics={
                                "has_audio": has_audio,
                                "has_speech": bool(dlg_refs),
                                "audio_codec": asset.audio_codec,
                            },
                            content_category=category,
                            quality_assessment=quality_label,
                            ai_relevance_score=0.65 if dlg_refs else 0.55,
                            confidence_score=0.8,
                            scene_index=int(scene.get("scene_index", s_idx)),
                            shot_type=str(scene.get("shot_type") or "medium"),
                        )
                    )

        return candidates
