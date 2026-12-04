from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.auto_edit import AutoEditResponse
from app.services.ai.auto_reel_service import AutoCreateReelRequest, AutoReelService
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["auto-reel"])


def get_auto_reel_service() -> AutoReelService:
    return AutoReelService()


@router.post(
    "/projects/{project_id}/auto-create-reel",
    response_model=AutoEditResponse,
    status_code=status.HTTP_200_OK,
)
def auto_create_reel(
    project_id: str,
    payload: AutoCreateReelRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    svc: AutoReelService = Depends(get_auto_reel_service),
) -> AutoEditResponse:
    return svc.auto_create_reel(
        db=db,
        project_id=project_id,
        request=payload,
        storage=storage,
    )
