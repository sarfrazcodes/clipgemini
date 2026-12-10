from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.reference_style import ReferenceReelStatusResponse
from app.services.ai.reference_reel_analyzer import ReferenceReelAnalyzer
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["reference-reel"])


@router.get(
    "/projects/{project_id}/reference-reel",
    response_model=ReferenceReelStatusResponse,
)
def get_reference_reel(
    project_id: str,
    db: Session = Depends(get_db),
) -> ReferenceReelStatusResponse:
    return ReferenceReelAnalyzer().get_reference_status(db, project_id)


@router.post(
    "/projects/{project_id}/reference-reel",
    response_model=ReferenceReelStatusResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_reference_reel(
    project_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> ReferenceReelStatusResponse:
    return await ReferenceReelAnalyzer().upload_or_replace_reference(
        db=db,
        project_id=project_id,
        upload_file=file,
        storage=storage,
    )


@router.post(
    "/projects/{project_id}/reference-reel/analyze",
    response_model=ReferenceReelStatusResponse,
)
def analyze_reference_reel(
    project_id: str,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> ReferenceReelStatusResponse:
    return ReferenceReelAnalyzer().analyze_reference(
        db=db,
        project_id=project_id,
        storage=storage,
        force=force,
    )


@router.delete(
    "/projects/{project_id}/reference-reel",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_reference_reel(
    project_id: str,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> None:
    ReferenceReelAnalyzer().remove_reference(
        db=db,
        project_id=project_id,
        storage=storage,
    )
