from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.models.media_asset import MediaAsset
from app.rendering.validator import RenderValidator
from app.schemas.music_analysis import MusicAnalysisRead
from app.services.audio.music_analysis_service import MusicAnalysisService
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["music-analysis"])


def get_music_service() -> MusicAnalysisService:
    return MusicAnalysisService()


@router.post("/assets/{asset_id}/music-analysis", response_model=MusicAnalysisRead)
def analyze_music_asset(
    asset_id: str,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    music_service: MusicAnalysisService = Depends(get_music_service),
) -> MusicAnalysisRead:
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise NotFoundError("Media asset not found.")
    record = music_service.analyze_asset(db, asset, storage, force=force)
    return MusicAnalysisRead.model_validate(record)


@router.get("/assets/{asset_id}/music-analysis", response_model=MusicAnalysisRead)
def get_music_analysis(
    asset_id: str,
    db: Session = Depends(get_db),
    music_service: MusicAnalysisService = Depends(get_music_service),
) -> MusicAnalysisRead:
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise NotFoundError("Media asset not found.")
    record = music_service.get_latest_analysis(db, asset_id)
    if record is None:
        raise NotFoundError("Music analysis has not been run for this asset.")
    return MusicAnalysisRead.model_validate(record)
