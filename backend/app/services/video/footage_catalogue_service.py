from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.media_asset import MediaAsset
from app.models.transcription import TranscriptionStatus
from app.models.video_analysis import AnalysisStatus, VideoAnalysis
from app.services import analysis_service, asset_service
from app.services.project_service import get_project_or_404
from app.services.transcription_service import get_latest_transcription
from app.services.video.candidate_segments import (
    CandidateSegment,
    CandidateSegmentService,
)


class UnifiedFootageCatalogueService:
    """Builds the unified multi-video candidate catalogue across all source footage."""

    def __init__(self, candidate_service: CandidateSegmentService | None = None) -> None:
        self.candidate_service = candidate_service or CandidateSegmentService()

    def build_project_catalogue(
        self,
        db: Session,
        project_id: str,
    ) -> dict[str, Any]:
        get_project_or_404(db, project_id)
        assets = asset_service.list_project_assets(db, project_id)

        source_videos = [
            a
            for a in assets
            if a.content_type.startswith("video/")
            and (a.asset_role or "other") != "reference_reel"
        ]
        source_images = [
            a
            for a in assets
            if a.content_type.startswith("image/")
            and (a.asset_role or "other") != "reference_reel"
        ]
        source_audio = [
            a
            for a in assets
            if a.content_type.startswith("audio/")
            and (a.asset_role or "other") != "reference_reel"
        ]

        assets_with_analyses: list[tuple[MediaAsset, VideoAnalysis]] = []
        unanalyzed_video_ids: list[str] = []
        tx_map: dict[str, dict[str, Any]] = {}

        for v in source_videos:
            tr = get_latest_transcription(db, v.id)
            if tr and tr.status == TranscriptionStatus.COMPLETED.value:
                words = tr.romanized_words_json or tr.words_json or []
                tx_map[v.id] = {
                    "full_text": tr.romanized_text or tr.full_text or "",
                    "language": tr.detected_language,
                    "words": words,
                }

            va = analysis_service.get_latest_analysis(db, v.id)
            if va is not None and va.status == AnalysisStatus.COMPLETED.value:
                assets_with_analyses.append((v, va))
            else:
                unanalyzed_video_ids.append(v.id)

        candidates: list[CandidateSegment] = self.candidate_service.build_candidates(
            assets_with_analyses, transcripts_by_asset=tx_map
        )

        # Even if a video isn't analyzed yet, surface basic duration fallback info separately
        return {
            "project_id": project_id,
            "total_source_videos": len(source_videos),
            "analyzed_videos_count": len(assets_with_analyses),
            "unanalyzed_video_ids": unanalyzed_video_ids,
            "total_images": len(source_images),
            "total_audio": len(source_audio),
            "total_source_duration_seconds": round(
                sum(float(v.duration_seconds or 0.0) for v in source_videos), 2
            ),
            "candidates": [c.model_dump(mode="json") for c in candidates],
            "transcripts_by_asset": {
                aid: {"full_text": data["full_text"], "language": data["language"]}
                for aid, data in tx_map.items()
            },
        }
