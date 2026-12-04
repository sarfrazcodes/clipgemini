from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.rendering.validator import RenderValidator
from app.schemas.brand_promo import BrandPromoRequest, BrandPromoResponse
from app.schemas.render_job import RenderJobCreateRequest
from app.services import render_job_service
from app.services.ai.brand_promo_director import BrandPromoDirector
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["brand-promo"])


def get_brand_promo_director() -> BrandPromoDirector:
    return BrandPromoDirector()


@router.post(
    "/projects/{project_id}/brand-promo",
    response_model=BrandPromoResponse,
    status_code=status.HTTP_200_OK,
)
def run_brand_promo(
    project_id: str,
    payload: BrandPromoRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    director: BrandPromoDirector = Depends(get_brand_promo_director),
) -> BrandPromoResponse:
    result = director.generate_brand_promo(
        db=db,
        project_id=project_id,
        request=payload,
        storage=storage,
    )
    if payload.auto_render and result.plan.plan is not None:
        captions_enabled = bool(result.plan.plan.captions)
        job = render_job_service.create_render_job(
            db,
            result.plan.id,
            storage,
            RenderValidator(),
            options=RenderJobCreateRequest(captions_enabled=captions_enabled),
        )
        result.render_job_id = job.id
    return result
