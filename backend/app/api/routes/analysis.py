from fastapi import APIRouter, BackgroundTasks, Depends, Response, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.video_analysis import (
    ProjectAnalysisResponse,
    VideoAnalysisRead,
    VideoAnalysisStatusRead,
)
from app.services import analysis_service
from app.services.ai.gemini_vision import GeminiVisionAnalyzer
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider
from app.services.video.frame_extractor import FrameExtractionService
from app.services.video.scene_detector import VideoSceneDetector

router = APIRouter(tags=["analysis"])


def get_scene_detector() -> VideoSceneDetector:
    return VideoSceneDetector()


def get_frame_extractor() -> FrameExtractionService:
    return FrameExtractionService()


def get_vision_analyzer() -> GeminiVisionAnalyzer:
    return GeminiVisionAnalyzer()


@router.post(
    "/assets/{asset_id}/analyze",
    response_model=VideoAnalysisRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def analyze_asset(
    asset_id: str,
    background_tasks: BackgroundTasks,
    response: Response,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    scene_detector: VideoSceneDetector = Depends(get_scene_detector),
    frame_extractor: FrameExtractionService = Depends(get_frame_extractor),
    vision_analyzer: GeminiVisionAnalyzer = Depends(get_vision_analyzer),
) -> VideoAnalysisRead:
    record, was_cached = analysis_service.enqueue_asset_analysis(
        db=db,
        asset_id=asset_id,
        background_tasks=background_tasks,
        storage=storage,
        scene_detector=scene_detector,
        frame_extractor=frame_extractor,
        vision_analyzer=vision_analyzer,
        force_refresh=False,
    )
    if was_cached:
        response.status_code = status.HTTP_200_OK
    return analysis_service.to_analysis_read(record)


@router.post(
    "/assets/{asset_id}/analyze/refresh",
    response_model=VideoAnalysisRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def refresh_asset_analysis(
    asset_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    scene_detector: VideoSceneDetector = Depends(get_scene_detector),
    frame_extractor: FrameExtractionService = Depends(get_frame_extractor),
    vision_analyzer: GeminiVisionAnalyzer = Depends(get_vision_analyzer),
) -> VideoAnalysisRead:
    record, _ = analysis_service.enqueue_asset_analysis(
        db=db,
        asset_id=asset_id,
        background_tasks=background_tasks,
        storage=storage,
        scene_detector=scene_detector,
        frame_extractor=frame_extractor,
        vision_analyzer=vision_analyzer,
        force_refresh=True,
    )
    return analysis_service.to_analysis_read(record)


@router.get("/assets/{asset_id}/analysis", response_model=VideoAnalysisRead)
def get_asset_analysis(
    asset_id: str,
    db: Session = Depends(get_db),
) -> VideoAnalysisRead:
    record = analysis_service.get_asset_analysis_or_404(db, asset_id)
    return analysis_service.to_analysis_read(record)


@router.get("/assets/{asset_id}/analysis/status", response_model=VideoAnalysisStatusRead)
def get_asset_analysis_status(
    asset_id: str,
    db: Session = Depends(get_db),
) -> VideoAnalysisStatusRead:
    return analysis_service.get_asset_analysis_status(db, asset_id)


@router.post(
    "/projects/{project_id}/analyze",
    response_model=ProjectAnalysisResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def analyze_project(
    project_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    scene_detector: VideoSceneDetector = Depends(get_scene_detector),
    frame_extractor: FrameExtractionService = Depends(get_frame_extractor),
    vision_analyzer: GeminiVisionAnalyzer = Depends(get_vision_analyzer),
) -> ProjectAnalysisResponse:
    return analysis_service.analyze_project_assets(
        db=db,
        project_id=project_id,
        background_tasks=background_tasks,
        storage=storage,
        scene_detector=scene_detector,
        frame_extractor=frame_extractor,
        vision_analyzer=vision_analyzer,
    )


@router.get("/projects/{project_id}/analysis", response_model=ProjectAnalysisResponse)
def get_project_analysis(
    project_id: str,
    db: Session = Depends(get_db),
) -> ProjectAnalysisResponse:
    return analysis_service.get_project_analyses(db, project_id)


@router.get("/projects/{project_id}/footage-catalogue")
def get_project_footage_catalogue(
    project_id: str,
    db: Session = Depends(get_db),
) -> dict:
    from app.services.video.footage_catalogue_service import UnifiedFootageCatalogueService

    return UnifiedFootageCatalogueService().build_project_catalogue(db, project_id)
