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
    """Return all media assets for a project ordered by user display order then newest first."""
    get_project_or_404(db, project_id)
    try:
        stmt = (
            select(MediaAsset)
            .where(MediaAsset.project_id == project_id)
            .order_by(MediaAsset.created_at.desc())
        )
        rows = list(db.scalars(stmt).all())
        rows.sort(
            key=lambda a: int((a.metadata_json or {}).get("display_order", 1_000_000))
        )
        return rows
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


def reorder_project_assets(
    db: Session, project_id: str, ordered_asset_ids: list[str]
) -> list[MediaAsset]:
    """Persist display order across project media assets without altering upload history."""
    assets = list_project_assets(db, project_id)
    by_id = {a.id: a for a in assets}
    order_map = {aid: idx for idx, aid in enumerate(ordered_asset_ids) if aid in by_id}
    next_idx = len(order_map)
    for asset in assets:
        meta = dict(asset.metadata_json or {})
        if asset.id in order_map:
            meta["display_order"] = order_map[asset.id]
        else:
            meta["display_order"] = next_idx
            next_idx += 1
        asset.metadata_json = meta
    db.commit()
    return list_project_assets(db, project_id)


async def upload_project_video(
    db: Session,
    project_id: str,
    upload_file: UploadFile,
    storage: StorageProvider,
    analyzer: VideoAnalyzer,
    asset_role: str = "other",
) -> MediaAsset:
    """Validate, stream to temp storage, probe with FFprobe, thumbnail, and persist."""
    from app.schemas.media_asset import ALLOWED_ASSET_ROLES

    settings = get_settings()
    get_project_or_404(db, project_id)

    clean_role = (asset_role or "other").strip()
    if clean_role not in ALLOWED_ASSET_ROLES:
        raise ValidationError(
            f"Unsupported asset role '{clean_role}'. Allowed: {', '.join(ALLOWED_ASSET_ROLES)}"
        )

    # Check per-media-type limits and total project storage before streaming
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

    if ext in settings.ALLOWED_IMAGE_EXTENSIONS:
        type_prefix, type_limit, type_label = "image/", settings.MAX_IMAGES_PER_PROJECT, "images"
    elif ext in settings.ALLOWED_AUDIO_EXTENSIONS:
        type_prefix, type_limit, type_label = "audio/", settings.MAX_AUDIO_PER_PROJECT, "audio files"
    else:
        video_limit = (
            min(settings.MAX_VIDEOS_PER_PROJECT, settings.MAX_CLIPS_PER_PROJECT)
            if settings.MAX_CLIPS_PER_PROJECT < 15
            else settings.MAX_VIDEOS_PER_PROJECT
        )
        type_prefix, type_limit, type_label = "video/", video_limit, "videos"

    if clean_role == "reference_reel":
        if ext not in settings.ALLOWED_VIDEO_EXTENSIONS:
            raise ValidationError(
                "Reference reel must be a video file (MP4, MOV, WebM, MKV)."
            )
    else:
        existing_type_count = db.scalar(
            select(func.count(MediaAsset.id)).where(
                MediaAsset.project_id == project_id,
                MediaAsset.content_type.like(f"{type_prefix}%"),
                MediaAsset.asset_role != "reference_reel",
            )
        ) or 0
        if existing_type_count >= type_limit:
            raise AppException(
                f"Project limit reached (max {type_limit} {type_label} per project).",
                status_code=400,
                error_code="project_limit_reached",
            )

    existing_bytes = db.scalar(
        select(func.coalesce(func.sum(MediaAsset.file_size_bytes), 0)).where(
            MediaAsset.project_id == project_id
        )
    ) or 0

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
            asset_role=clean_role,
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


def update_asset_role(db: Session, asset_id: str, asset_role: str) -> MediaAsset:
    """Assign or update the creative role of a MediaAsset."""
    from app.schemas.media_asset import ALLOWED_ASSET_ROLES

    if asset_role not in ALLOWED_ASSET_ROLES:
        raise ValidationError(
            f"Unsupported asset role '{asset_role}'. Allowed: {', '.join(ALLOWED_ASSET_ROLES)}"
        )
    asset = get_asset_or_404(db, asset_id)
    asset.asset_role = asset_role
    db.commit()
    db.refresh(asset)
    return asset


def reorder_project_assets(
    db: Session, project_id: str, ordered_asset_ids: list[str]
) -> list[MediaAsset]:
    """Persist display order across project media assets without altering upload history."""
    assets = list_project_assets(db, project_id)
    by_id = {a.id: a for a in assets}
    order_map = {aid: idx for idx, aid in enumerate(ordered_asset_ids) if aid in by_id}
    next_idx = len(order_map)
    for asset in assets:
        meta = dict(asset.metadata_json or {})
        if asset.id in order_map:
            meta["display_order"] = order_map[asset.id]
        else:
            meta["display_order"] = next_idx
            next_idx += 1
        asset.metadata_json = meta
    db.commit()
    return list_project_assets(db, project_id)


def search_asset_catalogue(
    db: Session,
    project_id: str,
    *,
    query: str | None = None,
    media_type: str | None = None,
    asset_role: str | None = None,
) -> dict:
    """Searchable project asset catalogue with type and role breakdowns."""
    assets = list_project_assets(db, project_id)
    counts_by_type = {"video": 0, "image": 0, "audio": 0}
    counts_by_role: dict[str, int] = {}

    for a in assets:
        if a.content_type.startswith("image/"):
            counts_by_type["image"] += 1
        elif a.content_type.startswith("audio/"):
            counts_by_type["audio"] += 1
        else:
            counts_by_type["video"] += 1
        role = a.asset_role or "other"
        counts_by_role[role] = counts_by_role.get(role, 0) + 1

    filtered = assets
    if query and query.strip():
        q = query.strip().lower()
        filtered = [
            a
            for a in filtered
            if q in a.original_filename.lower() or q in (a.asset_role or "").lower()
        ]
    if media_type and media_type in ("video", "image", "audio"):
        filtered = [a for a in filtered if a.content_type.startswith(f"{media_type}/")]
    if asset_role and asset_role.strip():
        filtered = [a for a in filtered if (a.asset_role or "other") == asset_role.strip()]

    return {
        "project_id": project_id,
        "total_count": len(filtered),
        "counts_by_type": counts_by_type,
        "counts_by_role": counts_by_role,
        "assets": filtered,
    }
