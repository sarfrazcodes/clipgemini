from typing import Literal
from pydantic import BaseModel, Field

from app.models.media_asset import MediaAsset
from app.models.video_analysis import VideoAnalysis


class CandidateSegment(BaseModel):
    """Eligible, validated source video segment derived from completed analysis."""

    candidate_id: str
    asset_id: str
    original_filename: str
    asset_duration_seconds: float = Field(gt=0.0)
    source_type: Literal["interesting_moment", "scene"]
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    duration: float = Field(gt=0.0)
    description: str
    visual_importance_score: float = Field(ge=0.0, le=1.0)
    visual_characteristics: list[str] = Field(default_factory=list)
    activities: list[str] = Field(default_factory=list)
    scene_index: int | None = None
    shot_type: str = "medium"


class CandidateSegmentService:
    """Constructs validated candidate segments from analyzed project assets."""

    def build_candidates(
        self,
        assets_with_analyses: list[tuple[MediaAsset, VideoAnalysis]],
    ) -> list[CandidateSegment]:
        candidates: list[CandidateSegment] = []

        for asset_idx, (asset, analysis) in enumerate(assets_with_analyses):
            asset_duration = asset.duration_seconds or 0.0
            if asset_duration <= 0.0:
                continue

            payload = analysis.analysis_json or {}
            moments = payload.get("interesting_moments") or []
            scenes = payload.get("scenes") or []
            env = payload.get("environment") or ""
            style = payload.get("visual_style") or ""
            global_activities = payload.get("activities") or []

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

                candidates.append(
                    CandidateSegment(
                        candidate_id=f"cand_{asset_idx}_m{m_idx}",
                        asset_id=asset.id,
                        original_filename=asset.original_filename,
                        asset_duration_seconds=asset_duration,
                        source_type="interesting_moment",
                        start_time=round(start_t, 3),
                        end_time=round(end_t, 3),
                        duration=dur,
                        description=str(moment.get("description") or "Interesting moment"),
                        visual_importance_score=float(
                            moment.get("visual_importance_score", 0.7)
                        ),
                        visual_characteristics=[v for v in (env, style) if v],
                        activities=list(global_activities),
                        shot_type="highlight",
                    )
                )
                asset_candidates_count += 1

            # 2. Add scenes as fallback (when no interesting moments) or complementary coverage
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

                    candidates.append(
                        CandidateSegment(
                            candidate_id=f"cand_{asset_idx}_s{s_idx}",
                            asset_id=asset.id,
                            original_filename=asset.original_filename,
                            asset_duration_seconds=asset_duration,
                            source_type="scene",
                            start_time=round(start_t, 3),
                            end_time=round(end_t, 3),
                            duration=dur,
                            description=str(scene.get("description") or f"Scene {s_idx + 1}"),
                            visual_importance_score=0.5,
                            visual_characteristics=list(scene.get("visible_elements") or []),
                            activities=list(scene.get("activities") or []),
                            scene_index=int(scene.get("scene_index", s_idx)),
                            shot_type=str(scene.get("shot_type") or "medium"),
                        )
                    )

        return candidates
