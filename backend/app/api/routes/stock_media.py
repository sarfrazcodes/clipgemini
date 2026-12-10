from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.media_asset import MediaAssetRead
from app.schemas.stock_media import (
    StockCreditsManifestResponse,
    StockMediaRecordRead,
    StockProviderStatus,
    StockQuerySuggestion,
    StockSearchRequest,
    StockSearchResponse,
    StockSelectRequest,
    StockSuggestQueriesRequest,
)
from app.services.stock.discovery_service import StockMediaDiscoveryService
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["stock-media"])


@router.get("/stock/providers", response_model=list[StockProviderStatus])
def list_stock_providers() -> list[StockProviderStatus]:
    return StockMediaDiscoveryService().list_provider_statuses()


@router.post(
    "/projects/{project_id}/stock/suggest-queries",
    response_model=list[StockQuerySuggestion],
)
def suggest_stock_queries(
    project_id: str,
    payload: StockSuggestQueriesRequest,
    db: Session = Depends(get_db),
) -> list[StockQuerySuggestion]:
    return StockMediaDiscoveryService().suggest_queries(
        db=db,
        project_id=project_id,
        user_prompt=payload.prompt,
        max_queries=payload.max_queries,
    )


@router.post("/projects/{project_id}/stock/search", response_model=StockSearchResponse)
def search_stock_media(
    project_id: str,
    payload: StockSearchRequest,
    db: Session = Depends(get_db),
) -> StockSearchResponse:
    from app.services.project_service import get_project_or_404

    get_project_or_404(db, project_id)
    return StockMediaDiscoveryService().search(
        query=payload.query,
        media_type=payload.media_type,
        orientation=payload.orientation,
        providers_filter=payload.providers,
        limit=payload.limit,
    )


@router.post(
    "/projects/{project_id}/stock/select",
    status_code=status.HTTP_201_CREATED,
)
def select_and_download_stock_asset(
    project_id: str,
    payload: StockSelectRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> dict:
    asset, rec = StockMediaDiscoveryService().select_and_download(
        db=db,
        project_id=project_id,
        candidate=payload.candidate,
        storage=storage,
        asset_role=payload.asset_role,
    )
    return {
        "asset": MediaAssetRead.model_validate(asset).model_dump(mode="json"),
        "provenance": StockMediaRecordRead(
            id=rec.id,
            project_id=rec.project_id,
            asset_id=rec.asset_id,
            provider=rec.provider,
            provider_asset_id=rec.provider_asset_id,
            creator=rec.creator,
            source_url=rec.source_url,
            original_media_url=rec.original_media_url,
            license_name=rec.license_name,
            license_url=rec.license_url,
            attribution_requirements=rec.attribution_requirements,
            selected_variant=rec.selected_variant,
            media_type=rec.media_type,
            query_used=rec.query_used,
            width=rec.width,
            height=rec.height,
            duration_seconds=rec.duration_seconds,
            downloaded_at=rec.downloaded_at,
        ).model_dump(mode="json"),
    }


@router.get(
    "/projects/{project_id}/stock/credits",
    response_model=StockCreditsManifestResponse,
)
def get_project_stock_credits(
    project_id: str,
    db: Session = Depends(get_db),
) -> StockCreditsManifestResponse:
    return StockMediaDiscoveryService().get_credits_manifest(db, project_id)
