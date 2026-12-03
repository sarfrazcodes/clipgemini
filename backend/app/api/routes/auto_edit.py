from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.rendering.validator import RenderValidator
from app.schemas.auto_edit import AutoEditRequest, AutoEditResponse
from app.schemas.render_job import RenderJobCreateRequest
from app.services import render_job_service
from app.services.ai.auto_edit_director import AutoEditDirector
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider
from app.services.transcription.subtitle_service import SubtitleStyleConfig

router = APIRouter(tags=["auto-edit"])


def get_auto_edit_director() -> AutoEditDirector:
    return AutoEditDirector()


@router.post(
    "/projects/{project_id}/auto-edit",
    response_model=AutoEditResponse,
    status_code=status.HTTP_200_OK,
)
def run_auto_edit(
    project_id: str,
    payload: AutoEditRequest,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    director: AutoEditDirector = Depends(get_auto_edit_director),
) -> AutoEditResponse:
    result = director.generate_auto_edit_plan(
        db=db,
        project_id=project_id,
        request=payload,
        storage=storage,
    )

    if payload.auto_render and result.plan.plan is not None:
        captions_enabled = payload.caption_style != "off" and bool(
            result.plan.plan.captions
        )
        sub_style = SubtitleStyleConfig(
            preset=result.plan.plan.subtitles.style_id,
            font_size=result.plan.plan.subtitles.font_size,
            position=result.plan.plan.subtitles.position,
            primary_color=result.plan.plan.subtitles.text_color,
            highlight_color=result.plan.plan.subtitles.highlight_color,
        )
        job = render_job_service.create_render_job(
            db,
            result.plan.id,
            storage,
            RenderValidator(),
            options=RenderJobCreateRequest(
                captions_enabled=captions_enabled,
                subtitle_style=sub_style if captions_enabled else None,
            ),
        )
        result.render_job_id = job.id

    return result
