from pathlib import Path
import re

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.database.session import get_db
from app.models.media_asset import MediaAsset
from app.schemas.media_asset import (
    AssetCatalogueResponse,
    AssetReorderRequest,
    AssetRoleUpdateRequest,
    MediaAssetRead,
)
from app.services import asset_service
from app.services.storage.base import StorageProvider
from app.services.storage.factory import get_storage_provider
from app.services.video.base import VideoAnalyzer
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer

router = APIRouter(tags=["assets"])

_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_STREAM_CHUNK_SIZE = 256 * 1024  # 256 KB


def get_video_analyzer() -> VideoAnalyzer:
    return FFmpegVideoAnalyzer()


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
    "/projects/{project_id}/assets",
    response_model=MediaAssetRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_project_asset(
    project_id: str,
    file: UploadFile = File(...),
    asset_role: str = Query(default="other"),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
    analyzer: VideoAnalyzer = Depends(get_video_analyzer),
) -> MediaAsset:
    """Upload a video, image, audio, or reference reel asset to a project."""
    return await asset_service.upload_project_video(
        db=db,
        project_id=project_id,
        upload_file=file,
        storage=storage,
        analyzer=analyzer,
        asset_role=asset_role,
    )


@router.get(
    "/projects/{project_id}/assets",
    response_model=list[MediaAssetRead],
)
def list_project_assets(
    project_id: str,
    db: Session = Depends(get_db),
) -> list[MediaAsset]:
    """List all media assets belonging to a project."""
    return asset_service.list_project_assets(db, project_id)


@router.get("/projects/{project_id}/assets/catalogue", response_model=AssetCatalogueResponse)
def get_project_asset_catalogue(
    project_id: str,
    q: str | None = Query(default=None),
    media_type: str | None = Query(default=None),
    asset_role: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> AssetCatalogueResponse:
    """Searchable project asset catalogue with role and media-type summaries."""
    data = asset_service.search_asset_catalogue(
        db=db,
        project_id=project_id,
        query=q,
        media_type=media_type,
        asset_role=asset_role,
    )
    return AssetCatalogueResponse(
        project_id=data["project_id"],
        total_count=data["total_count"],
        counts_by_type=data["counts_by_type"],
        counts_by_role=data["counts_by_role"],
        assets=[MediaAssetRead.model_validate(a) for a in data["assets"]],
    )


@router.post("/projects/{project_id}/assets/reorder", response_model=list[MediaAssetRead])
def reorder_project_assets(
    project_id: str,
    payload: AssetReorderRequest,
    db: Session = Depends(get_db),
) -> list[MediaAsset]:
    """Persist display ordering for uploaded source videos and project assets."""
    return asset_service.reorder_project_assets(db, project_id, payload.asset_ids)


@router.patch("/assets/{asset_id}/role", response_model=MediaAssetRead)
def update_asset_role(
    asset_id: str,
    payload: AssetRoleUpdateRequest,
    db: Session = Depends(get_db),
) -> MediaAsset:
    """Assign or update a MediaAsset's creative role."""
    return asset_service.update_asset_role(
        db=db, asset_id=asset_id, asset_role=payload.asset_role
    )


@router.get("/assets/{asset_id}", response_model=MediaAssetRead)
def get_asset(
    asset_id: str,
    db: Session = Depends(get_db),
) -> MediaAsset:
    """Retrieve metadata for a single media asset."""
    return asset_service.get_asset_or_404(db, asset_id)


@router.get("/assets/{asset_id}/preview")
def preview_asset(
    asset_id: str,
    range_header: str | None = Header(default=None, alias="Range"),
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> Response:
    """Stream video for browser playback with HTTP Range support for seeking."""
    asset = asset_service.get_asset_or_404(db, asset_id)
    file_path = storage.get_file_path(asset.storage_key)
    if not file_path.is_file():
        raise NotFoundError("Media file is missing from storage.")

    file_size = file_path.stat().st_size
    if file_size == 0:
        raise NotFoundError("Media file is empty.")

    if range_header is None:
        return StreamingResponse(
            _iter_file_range(file_path, 0, file_size - 1),
            status_code=status.HTTP_200_OK,
            media_type=asset.content_type,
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
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    end = min(end, file_size - 1)
    content_length = end - start + 1

    return StreamingResponse(
        _iter_file_range(file_path, start, end),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=asset.content_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
        },
    )


@router.get("/assets/{asset_id}/thumbnail")
def get_asset_thumbnail(
    asset_id: str,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> FileResponse:
    """Return the generated JPEG thumbnail for a media asset."""
    asset = asset_service.get_asset_or_404(db, asset_id)
    if not asset.thumbnail_key:
        raise NotFoundError("Thumbnail not available for this asset.")

    thumb_path = storage.get_file_path(asset.thumbnail_key)
    if not thumb_path.is_file():
        raise NotFoundError("Thumbnail file is missing from storage.")

    return FileResponse(path=thumb_path, media_type="image/jpeg")


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(
    asset_id: str,
    db: Session = Depends(get_db),
    storage: StorageProvider = Depends(get_storage_provider),
) -> Response:
    """Delete a media asset and its stored video and thumbnail files."""
    asset_service.delete_asset(db, asset_id, storage)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
