from functools import lru_cache

from app.core.config import get_settings
from app.services.storage.base import StorageProvider
from app.services.storage.local import LocalStorageProvider
from app.services.storage.s3 import S3StorageProvider


@lru_cache
def get_storage_provider() -> StorageProvider:
    """Return the active storage provider based on configuration."""
    settings = get_settings()
    if settings.STORAGE_BACKEND.lower() in {"r2", "s3"}:
        return S3StorageProvider(
            bucket_name=settings.R2_BUCKET_NAME,
            endpoint_url=settings.R2_ENDPOINT_URL,
            access_key_id=settings.R2_ACCESS_KEY_ID,
            secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        )
    return LocalStorageProvider(root_dir=settings.LOCAL_STORAGE_PATH)
