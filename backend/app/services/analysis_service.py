import hashlib
from typing import Callable

from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, NotFoundError
from app.core.logging import get_logger
from app.database.session import SessionLocal
from app.models.media_asset import MediaAsset
from app.models.video_analysis import AnalysisStage, AnalysisStatus, VideoAnalysis
from app.schemas.video_analysis import (
    ProjectAnalysisResponse,
    VideoAnalysisDocument,
    VideoAnalysisRead,
    VideoAnalysisStatusRead,
)
from app.services.ai.gemini_vision import GeminiVisionAnalyzer
from app.services.asset_service import get_asset_or_404
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageProvider
from app.services.video.frame_extractor import ExtractedFrame, FrameExtractionService
from app.services.video.scene_detector import VideoSceneDetector

logger = get_logger(__name__)


def compute_content_fingerprint(asset: MediaAsset) -> str:
    settings = get_settings()
    raw = (
        f"{asset.storage_key}|{asset.file_size_bytes}|{asset.duration_seconds}|"
        f"{settings.GEMINI_MODEL}|{settings.ANALYSIS_MAX_FRAMES}|{settings.ANALYSIS_SCENE_THRESHOLD}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_latest_analysis(db: Session, asset_id: str) -> VideoAnalysis | None:
    stmt = (
        select(VideoAnalysis)
        .where(VideoAnalysis.asset_id == asset_id)
        .order_by(VideoAnalysis.created_at.desc())
        .limit(1)
    )
    return db.scalar(stmt)


def to_analysis_read(record: VideoAnalysis) -> VideoAnalysisRead:
    payload = record.analysis_json or {}
    return VideoAnalysisRead(
        id=record.id,
        asset_id=record.asset_id,
        status=record.status,
        stage=record.stage,
        progress_percent=record.progress_percent,
        summary=record.summary or payload.get("summary"),
        environment=payload.get("environment"),
        visual_style=payload.get("visual_style"),
        activities=payload.get("activities", []),
        objects=payload.get("objects", []),
        people_present=payload.get("people_present"),
        camera_observations=payload.get("camera_observations"),
        mood=payload.get("mood"),
        scenes=payload.get("scenes", []),
        interesting_moments=payload.get("interesting_moments", []),
        model_used=record.model_used,
        error_message=record.error_message,
        analyzed_at=record.updated_at if record.status == AnalysisStatus.COMPLETED.value else None,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _update_job_progress(
    db: Session,
    record: VideoAnalysis,
    *,
    status: AnalysisStatus | None = None,
    stage: AnalysisStage | None = None,
    progress: int | None = None,
    error_message: str | None = None,
) -> None:
    if status is not None:
        record.status = status.value
    if stage is not None:
        record.stage = stage.value
    if progress is not None:
        record.progress_percent = progress
    if error_message is not None:
        record.error_message = error_message
    db.commit()
    db.refresh(record)


def execute_analysis_job(
    analysis_id: str,
    session_factory: Callable[[], Session],
    storage: StorageProvider,
    scene_detector: VideoSceneDetector,
    frame_extractor: FrameExtractionService,
    vision_analyzer: GeminiVisionAnalyzer,
) -> None:
    """Background worker function for analyzing a single video asset."""
    db = session_factory()
    frames: list[ExtractedFrame] = []
    try:
        record = db.get(VideoAnalysis, analysis_id)
        if record is None:
            return

        asset = db.get(MediaAsset, record.asset_id)
        if asset is None:
            _update_job_progress(
                db,
                record,
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_message="Associated media asset no longer exists.",
            )
            return

        video_path = storage.get_file_path(asset.storage_key)
        if not video_path.is_file():
            _update_job_progress(
                db,
                record,
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_message="Video file is missing from storage.",
            )
            return

        duration = asset.duration_seconds or 0.0
        if duration <= 0.0:
            _update_job_progress(
                db,
                record,
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_message="Video duration is unavailable or zero.",
            )
            return

        _update_job_progress(
            db,
            record,
            status=AnalysisStatus.PROCESSING,
            stage=AnalysisStage.DETECTING_SCENES,
            progress=20,
        )
        scenes = scene_detector.detect_scenes(video_path, duration)

        _update_job_progress(
            db,
            record,
            stage=AnalysisStage.EXTRACTING_FRAMES,
            progress=45,
        )
        frames = frame_extractor.extract_frames(
            video_path=video_path,
            project_id=asset.project_id,
            asset_id=asset.id,
            duration_seconds=duration,
            scenes=scenes,
            storage=storage,
        )

        _update_job_progress(
            db,
            record,
            stage=AnalysisStage.ANALYZING_VISUALS,
            progress=75,
        )
        doc, model_used = vision_analyzer.analyze_frames(
            frames=frames,
            scenes=scenes,
            duration_seconds=duration,
        )

        _update_job_progress(
            db,
            record,
            stage=AnalysisStage.SAVING_RESULTS,
            progress=95,
        )
        validated_doc = VideoAnalysisDocument.model_validate(doc.model_dump())
        record.summary = validated_doc.summary
        record.analysis_json = validated_doc.model_dump()
        record.model_used = model_used
        record.error_message = None
        record.status = AnalysisStatus.COMPLETED.value
        record.stage = AnalysisStage.COMPLETED.value
        record.progress_percent = 100
        db.commit()
    except AppException as exc:
        db.rollback()
        record = db.get(VideoAnalysis, analysis_id)
        if record is not None:
            _update_job_progress(
                db,
                record,
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_message=exc.message,
            )
    except Exception as exc:
        db.rollback()
        logger.exception("Unhandled error in analysis job %s", analysis_id)
        record = db.get(VideoAnalysis, analysis_id)
        if record is not None:
            _update_job_progress(
                db,
                record,
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_message=f"Analysis failed: {exc}",
            )
    finally:
        frame_extractor.cleanup_frames(frames)
        db.close()


def enqueue_asset_analysis(
    db: Session,
    asset_id: str,
    background_tasks: BackgroundTasks,
    storage: StorageProvider,
    scene_detector: VideoSceneDetector,
    frame_extractor: FrameExtractionService,
    vision_analyzer: GeminiVisionAnalyzer,
    *,
    force_refresh: bool = False,
    session_factory: Callable[[], Session] | None = None,
) -> tuple[VideoAnalysis, bool]:
    """Queue an analysis job for an asset or return cached result. Returns (record, was_cached)."""
    settings = get_settings()
    asset = get_asset_or_404(db, asset_id)
    fingerprint = compute_content_fingerprint(asset)
    latest = get_latest_analysis(db, asset_id)

    if latest is not None and latest.status in (
        AnalysisStatus.PENDING.value,
        AnalysisStatus.PROCESSING.value,
    ):
        raise AppException(
            "Analysis is already in progress for this asset.",
            status_code=409,
            error_code="analysis_in_progress",
        )

    if (
        not force_refresh
        and latest is not None
        and latest.status == AnalysisStatus.COMPLETED.value
        and latest.content_fingerprint == fingerprint
    ):
        return latest, True

    if not settings.GEMINI_API_KEY.strip():
        raise AppException(
            "GEMINI_API_KEY is not configured. Add it to backend/.env to run AI analysis.",
            status_code=400,
            error_code="missing_gemini_credentials",
        )

    next_version = (latest.analysis_version + 1) if latest is not None else 1
    record = VideoAnalysis(
        asset_id=asset.id,
        status=AnalysisStatus.PENDING.value,
        stage=AnalysisStage.QUEUED.value,
        progress_percent=0,
        content_fingerprint=fingerprint,
        analysis_version=next_version,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            "Failed to create analysis job.",
            status_code=500,
            error_code="database_error",
        ) from exc

    background_tasks.add_task(
        execute_analysis_job,
        record.id,
        session_factory or SessionLocal,
        storage,
        scene_detector,
        frame_extractor,
        vision_analyzer,
    )
    return record, False


def get_asset_analysis_or_404(db: Session, asset_id: str) -> VideoAnalysis:
    get_asset_or_404(db, asset_id)
    latest = get_latest_analysis(db, asset_id)
    if latest is None:
        raise NotFoundError(f"No analysis found for asset '{asset_id}'.")
    return latest


def get_asset_analysis_status(db: Session, asset_id: str) -> VideoAnalysisStatusRead:
    record = get_asset_analysis_or_404(db, asset_id)
    return VideoAnalysisStatusRead(
        id=record.id,
        asset_id=record.asset_id,
        status=record.status,
        stage=record.stage,
        progress_percent=record.progress_percent,
        error_message=record.error_message,
        updated_at=record.updated_at,
    )


def analyze_project_assets(
    db: Session,
    project_id: str,
    background_tasks: BackgroundTasks,
    storage: StorageProvider,
    scene_detector: VideoSceneDetector,
    frame_extractor: FrameExtractionService,
    vision_analyzer: GeminiVisionAnalyzer,
    session_factory: Callable[[], Session] | None = None,
) -> ProjectAnalysisResponse:
    get_project_or_404(db, project_id)
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(
                MediaAsset.project_id == project_id,
                MediaAsset.content_type.like("video/%"),
                MediaAsset.asset_role != "reference_reel",
            )
            .order_by(MediaAsset.created_at.desc())
        ).all()
    )
    results: list[VideoAnalysisRead] = []
    for asset in assets:
        latest = get_latest_analysis(db, asset.id)
        if latest is not None and latest.status in (
            AnalysisStatus.PENDING.value,
            AnalysisStatus.PROCESSING.value,
        ):
            results.append(to_analysis_read(latest))
            continue

        record, _ = enqueue_asset_analysis(
            db=db,
            asset_id=asset.id,
            background_tasks=background_tasks,
            storage=storage,
            scene_detector=scene_detector,
            frame_extractor=frame_extractor,
            vision_analyzer=vision_analyzer,
            force_refresh=False,
            session_factory=session_factory,
        )
        results.append(to_analysis_read(record))

    return ProjectAnalysisResponse(
        project_id=project_id,
        total_assets=len(assets),
        analyses=results,
    )


def get_project_analyses(db: Session, project_id: str) -> ProjectAnalysisResponse:
    get_project_or_404(db, project_id)
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(
                MediaAsset.project_id == project_id,
                MediaAsset.content_type.like("video/%"),
                MediaAsset.asset_role != "reference_reel",
            )
            .order_by(MediaAsset.created_at.desc())
        ).all()
    )
    results: list[VideoAnalysisRead] = []
    for asset in assets:
        latest = get_latest_analysis(db, asset.id)
        if latest is not None:
            results.append(to_analysis_read(latest))

    return ProjectAnalysisResponse(
        project_id=project_id,
        total_assets=len(assets),
        analyses=results,
    )
