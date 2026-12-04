from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.rendering.validator import RenderValidator
from app.schemas.render_job import RenderJobCreateRequest
from app.schemas.viral_reel import ViralReelRequest, ViralReelResponse
from app.services import render_job_service
from app.services.ai.viral_reel_director import ViralReelDirector
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["viral-reel"])


def get_viral_reel_director() -> ViralReelDirector:
    return ViralReelDirector()


@router.post(
    "/projects/{project_id}/viral-reel",
    response_model=ViralReelResponse,
    status_code=status.HTTP_200_OK,
)
def run_viral_reel_director(
    project_id: str,
    payload: ViralReelRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    director: ViralReelDirector = Depends(get_viral_reel_director),
) -> ViralReelResponse:
    result = director.generate_viral_reel(
        db=db,
        project_id=project_id,
        request=payload,
        storage=storage,
    )
    if payload.auto_render and result.plan.plan is not None:
        captions_enabled = payload.caption_style != "off" and bool(result.plan.plan.captions)
        job = render_job_service.create_render_job(
            db,
            result.plan.id,
            storage,
            RenderValidator(),
            options=RenderJobCreateRequest(captions_enabled=captions_enabled),
        )
        result.render_job_id = job.id
    return result
