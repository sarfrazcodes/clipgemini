from pathlib import Path
import uuid

from fastapi import UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.core.security import sanitize_filename
from app.models.media_asset import MediaAsset
from app.services.project_service import get_project_or_404
from app.services.storage.base import StorageCategory, StorageProvider
from app.services.video.base import VideoAnalyzer

logger = get_logger(__name__)


def _unlink_quietly(path: Path | None) -> None:
    if path is not None and path.is_file():
        try:
            path.unlink()
        except OSError:
            logger.warning("Failed to remove temporary file: %s", path)


def list_project_assets(db: Session, project_id: str) -> list[MediaAsset]:
    """Return all media assets for a project ordered newest first."""
    get_project_or_404(db, project_id)
    try:
        stmt = (
            select(MediaAsset)
            .where(MediaAsset.project_id == project_id)
            .order_by(MediaAsset.created_at.desc())
        )
        return list(db.scalars(stmt).all())
    except SQLAlchemyError as exc:
        logger.exception("Database error listing assets for project %s", project_id)
        raise AppException(
            "Database error while listing project assets.",
            status_code=503,
            error_code="database_error",
        ) from exc


def get_asset_or_404(db: Session, asset_id: str) -> MediaAsset:
    """Retrieve a MediaAsset by ID or raise NotFoundError."""
    try:
        asset = db.get(MediaAsset, asset_id)
    except SQLAlchemyError as exc:
        logger.exception("Database error fetching asset %s", asset_id)
        raise AppException(
            "Database error while fetching asset.",
            status_code=503,
            error_code="database_error",
        ) from exc
    if asset is None:
        raise NotFoundError(f"Media asset '{asset_id}' not found.")
    return asset


async def upload_project_video(
    db: Session,
    project_id: str,
    upload_file: UploadFile,
    storage: StorageProvider,
    analyzer: VideoAnalyzer,
) -> MediaAsset:
    """Validate, stream to temp storage, probe with FFprobe, thumbnail, and persist."""
    settings = get_settings()
    get_project_or_404(db, project_id)

    # Check clip count and total project storage before streaming
    existing_count = db.scalar(
        select(func.count(MediaAsset.id)).where(MediaAsset.project_id == project_id)
    ) or 0
    if existing_count >= settings.MAX_CLIPS_PER_PROJECT:
        raise AppException(
            f"Project clip limit reached (max {settings.MAX_CLIPS_PER_PROJECT} clips per project).",
            status_code=400,
            error_code="project_limit_reached",
        )

    existing_bytes = db.scalar(
        select(func.coalesce(func.sum(MediaAsset.file_size_bytes), 0)).where(
            MediaAsset.project_id == project_id
        )
    ) or 0

    raw_filename = upload_file.filename or ""
    safe_original_name = sanitize_filename(raw_filename)
    ext = Path(safe_original_name).suffix.lower()
    allowed_exts = (
        settings.ALLOWED_VIDEO_EXTENSIONS
        + settings.ALLOWED_IMAGE_EXTENSIONS
        + settings.ALLOWED_AUDIO_EXTENSIONS
    )
    if ext not in allowed_exts:
        raise ValidationError(
            f"Unsupported media format '{ext}'. Supported: MP4, MOV, WebM, MKV, JPG, PNG, WebP, MP3, WAV, AAC, M4A."
        )

    asset_id = str(uuid.uuid4())
    temp_video_path = storage.allocate_temp_path(f"{project_id}/{asset_id}{ext}")
    temp_thumb_path = storage.allocate_temp_path(f"{project_id}/{asset_id}_thumb.jpg")
    promoted_video_key: str | None = None
    promoted_thumb_key: str | None = None

    try:
        total_bytes = 0
        with temp_video_path.open("wb") as out_file:
            while True:
                chunk = await upload_file.read(settings.UPLOAD_CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > settings.max_video_size_bytes:
                    raise AppException(
                        f"Video exceeds maximum allowed size of {settings.MAX_VIDEO_SIZE_MB} MB.",
                        status_code=413,
                        error_code="file_too_large",
                    )
                if existing_bytes + total_bytes > settings.max_project_storage_bytes:
                    raise AppException(
                        f"Project storage limit of {settings.MAX_PROJECT_STORAGE_MB} MB exceeded.",
                        status_code=400,
                        error_code="project_storage_limit_reached",
                    )
                out_file.write(chunk)

        if total_bytes == 0:
            raise ValidationError("Uploaded video file is empty.")

        # Extract and validate real media metadata using FFprobe off the event loop
        probe_fn = getattr(analyzer, "probe_any_media", analyzer.probe_metadata)
        metadata = await run_in_threadpool(probe_fn, temp_video_path)

        # Atomically promote validated media into uploads/
        promoted_video_key = storage.promote_temp_file(
            temp_video_path,
            StorageCategory.UPLOADS,
            f"{project_id}/{asset_id}{ext}",
        )

        # Best-effort thumbnail generation for videos and images
        if ext in settings.ALLOWED_VIDEO_EXTENSIONS or ext in settings.ALLOWED_IMAGE_EXTENSIONS:
            try:
                final_video_path = storage.get_file_path(promoted_video_key)
                duration = metadata.get("duration_seconds") or 0.0
                thumb_ts = (
                    min(1.0, duration * 0.25)
                    if (duration > 0 and ext in settings.ALLOWED_VIDEO_EXTENSIONS)
                    else 0.0
                )
                await run_in_threadpool(
                    analyzer.generate_thumbnail,
                    final_video_path,
                    temp_thumb_path,
                    thumb_ts,
                )
                promoted_thumb_key = storage.promote_temp_file(
                    temp_thumb_path,
                    StorageCategory.THUMBNAILS,
                    f"{project_id}/{asset_id}.jpg",
                )
            except Exception as exc:
                logger.warning("Thumbnail generation skipped for asset %s: %s", asset_id, exc)
                promoted_thumb_key = None

        asset = MediaAsset(
            id=asset_id,
            project_id=project_id,
            original_filename=safe_original_name,
            storage_key=promoted_video_key,
            thumbnail_key=promoted_thumb_key,
            content_type=metadata["detected_mime_type"],
            file_size_bytes=total_bytes,
            duration_seconds=metadata.get("duration_seconds"),
            width=metadata.get("width"),
            height=metadata.get("height"),
            frame_rate=metadata.get("frame_rate"),
            video_codec=metadata.get("video_codec"),
            audio_codec=metadata.get("audio_codec"),
            container_format=metadata.get("container_format"),
            upload_status="completed",
            metadata_json=metadata,
        )

        try:
            db.add(asset)
            db.commit()
            db.refresh(asset)
            return asset
        except SQLAlchemyError as exc:
            db.rollback()
            if promoted_video_key:
                storage.delete_file(promoted_video_key)
            if promoted_thumb_key:
                storage.delete_file(promoted_thumb_key)
            logger.exception("Database error persisting asset %s", asset_id)
            raise AppException(
                "Failed to save uploaded media record.",
                status_code=500,
                error_code="database_error",
            ) from exc
    finally:
        await upload_file.close()
        _unlink_quietly(temp_video_path)
        _unlink_quietly(temp_thumb_path)


def delete_asset(db: Session, asset_id: str, storage: StorageProvider) -> None:
    """Delete an asset from the database and remove its stored video and thumbnail."""
    asset = get_asset_or_404(db, asset_id)
    video_key = asset.storage_key
    thumb_key = asset.thumbnail_key
    try:
        db.delete(asset)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error deleting asset %s", asset_id)
        raise AppException(
            "Failed to delete media asset.",
            status_code=500,
            error_code="database_error",
        ) from exc

    storage.delete_file(video_key)
    if thumb_key:
        storage.delete_file(thumb_key)
