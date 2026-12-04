from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.asset_request import (
    StudioAssetRequestCreate,
    StudioAssetRequestFulfill,
    StudioAssetRequestRead,
)
from app.services import asset_request_service

router = APIRouter(tags=["asset-requests"])


@router.get(
    "/projects/{project_id}/asset-requests",
    response_model=list[StudioAssetRequestRead],
)
def list_project_asset_requests(
    project_id: str,
    db: Session = Depends(get_db),
) -> list[StudioAssetRequestRead]:
    rows = asset_request_service.list_asset_requests(db, project_id)
    return [StudioAssetRequestRead.model_validate(r) for r in rows]


@router.post(
    "/projects/{project_id}/asset-requests",
    response_model=StudioAssetRequestRead,
    status_code=status.HTTP_201_CREATED,
)
def create_project_asset_request(
    project_id: str,
    payload: StudioAssetRequestCreate,
    db: Session = Depends(get_db),
) -> StudioAssetRequestRead:
    row = asset_request_service.create_asset_request(db, project_id, payload)
    return StudioAssetRequestRead.model_validate(row)


@router.post(
    "/asset-requests/{request_id}/fulfill",
    response_model=StudioAssetRequestRead,
)
def fulfill_project_asset_request(
    request_id: str,
    payload: StudioAssetRequestFulfill,
    db: Session = Depends(get_db),
) -> StudioAssetRequestRead:
    row = asset_request_service.fulfill_asset_request(db, request_id, payload.asset_ids)
    return StudioAssetRequestRead.model_validate(row)


@router.post(
    "/asset-requests/{request_id}/skip",
    response_model=StudioAssetRequestRead,
)
def skip_project_asset_request(
    request_id: str,
    db: Session = Depends(get_db),
) -> StudioAssetRequestRead:
    row = asset_request_service.skip_asset_request(db, request_id)
    return StudioAssetRequestRead.model_validate(row)


@router.get("/projects/{project_id}/copilot/suggestions")
def get_smart_copilot_suggestions(
    project_id: str,
    db: Session = Depends(get_db),
) -> dict[str, list[str]]:
    return {
        "suggestions": asset_request_service.build_smart_prompt_suggestions(
            db, project_id
        )
    }
