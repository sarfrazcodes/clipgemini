from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.media_asset import MediaAsset
from app.schemas.health import HealthResponse
from app.services.storage.factory import get_storage_provider

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return service health status."""
    settings = get_settings()
    return HealthResponse(status="healthy", application=settings.APP_NAME)


@router.get("/health/storage")
def storage_and_db_health(db: Session = Depends(get_db)) -> dict:
    """Report database connectivity, active storage backend, and Free-tier quota usage."""
    settings = get_settings()
    db_ok = False
    db_dialect = "unknown"
    total_bytes = 0
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
        db_dialect = db.bind.dialect.name if db.bind is not None else "unknown"
        total_bytes = int(
            db.scalar(select(func.coalesce(func.sum(MediaAsset.file_size_bytes), 0))) or 0
        )
    except Exception:
        db_ok = False

    storage = get_storage_provider()
    storage_ok = True
    if hasattr(storage, "check_health"):
        storage_ok = bool(storage.check_health())

    used_mb = round(total_bytes / (1024 * 1024), 2)
    max_mb = settings.MAX_TOTAL_APP_STORAGE_MB
    return {
        "database_ok": db_ok,
        "database_dialect": db_dialect,
        "storage_backend": settings.STORAGE_BACKEND.lower(),
        "storage_ok": storage_ok,
        "used_storage_mb": used_mb,
        "max_storage_mb": max_mb,
        "max_single_file_mb": settings.MAX_SINGLE_FILE_MB,
        "approaching_limit": used_mb >= max_mb * 0.8,
    }
