from pathlib import Path
import re

from fastapi import APIRouter, Body, Depends, Header, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.database.session import get_db
from app.models.render_job import RenderJobStatus
from app.rendering.validator import RenderValidator
from app.schemas.render_job import RenderJobCreateRequest, RenderJobRead
from app.services import render_job_service
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["render-jobs"])

_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_STREAM_CHUNK_SIZE = 256 * 1024


def get_render_validator() -> RenderValidator:
    return RenderValidator()


def _iter_file_range(file_path: Path, start: int, end: int):
    remaining = end - start + 1
    with file_path.open("rb") as f:
        f.seek(start)
        while remaining > 0:
            chunk = f.read(min(_STREAM_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.post(
    "/editing-plans/{plan_id}/render",
    response_model=RenderJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_render_job(
    plan_id: str,
    payload: RenderJobCreateRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    validator: RenderValidator = Depends(get_render_validator),
) -> RenderJobRead:
    job = render_job_service.create_render_job(db, plan_id, storage, validator, options=payload)
    return RenderJobRead.model_validate(job)


@router.get("/render-jobs/{render_job_id}", response_model=RenderJobRead)
def get_render_job(
    render_job_id: str,
    db: Session = Depends(get_db),
) -> RenderJobRead:
    job = render_job_service.get_render_job_or_404(db, render_job_id)
    return RenderJobRead.model_validate(job)


@router.get("/projects/{project_id}/render-jobs", response_model=list[RenderJobRead])
def list_project_render_jobs(
    project_id: str,
    db: Session = Depends(get_db),
) -> list[RenderJobRead]:
    jobs = render_job_service.list_project_render_jobs(db, project_id)
    return [RenderJobRead.model_validate(j) for j in jobs]


@router.post("/render-jobs/{render_job_id}/cancel", response_model=RenderJobRead)
def cancel_render_job(
    render_job_id: str,
    db: Session = Depends(get_db),
) -> RenderJobRead:
    job = render_job_service.cancel_render_job(db, render_job_id)
    return RenderJobRead.model_validate(job)


@router.get("/render-jobs/{render_job_id}/download")
def download_render_output(
    render_job_id: str,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> FileResponse:
    job = render_job_service.get_render_job_or_404(db, render_job_id)
    if job.status != RenderJobStatus.COMPLETED.value or not job.output_storage_key:
        raise ValidationError("Render output is not available for download.")

    file_path = storage.get_file_path(job.output_storage_key)
    if not file_path.is_file():
        raise NotFoundError("Rendered MP4 file is missing from storage.")

    return FileResponse(
        path=file_path,
        media_type="video/mp4",
        filename=job.output_filename or f"clipgemini_render_{job.id[:8]}.mp4",
    )


@router.get("/render-jobs/{render_job_id}/preview")
def preview_render_output(
    render_job_id: str,
    range_header: str | None = Header(default=None, alias="Range"),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> Response:
    job = render_job_service.get_render_job_or_404(db, render_job_id)
    if job.status != RenderJobStatus.COMPLETED.value or not job.output_storage_key:
        raise ValidationError("Render output is not available for preview.")

    file_path = storage.get_file_path(job.output_storage_key)
    if not file_path.is_file():
        raise NotFoundError("Rendered MP4 file is missing from storage.")

    file_size = file_path.stat().st_size
    if file_size == 0:
        raise NotFoundError("Rendered MP4 file is empty.")

    if range_header is None:
        return StreamingResponse(
            _iter_file_range(file_path, 0, file_size - 1),
            status_code=status.HTTP_200_OK,
            media_type="video/mp4",
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
            },
        )

    match = _RANGE_HEADER_RE.match(range_header.strip())
    if not match:
        raise ValidationError("Invalid Range header.")

    start_str, end_str = match.groups()
    if start_str == "" and end_str == "":
        raise ValidationError("Invalid Range header.")

    if start_str == "":
        suffix_length = int(end_str)
        start = max(0, file_size - suffix_length)
        end = file_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1

    if start >= file_size or end < start:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    end = min(end, file_size - 1)
    content_length = end - start + 1

    return StreamingResponse(
        _iter_file_range(file_path, start, end),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type="video/mp4",
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
        },
    )
