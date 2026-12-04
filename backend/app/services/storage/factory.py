from functools import lru_cache

from app.core.config import get_settings
from app.services.storage.base import StorageProvider
from app.services.storage.local import LocalStorageProvider
from app.services.storage.s3 import S3StorageProvider
from app.services.storage.supabase_storage import SupabaseStorageProvider


@lru_cache
def get_storage_provider() -> StorageProvider:
    """Return the active storage provider based on configuration."""
    settings = get_settings()
    backend = settings.STORAGE_BACKEND.lower().strip()
    if backend == "supabase":
        return SupabaseStorageProvider(
            supabase_url=settings.SUPABASE_URL,
            secret_key=settings.SUPABASE_SECRET_KEY,
            bucket_originals=settings.SUPABASE_BUCKET_ORIGINALS,
            bucket_derived=settings.SUPABASE_BUCKET_DERIVED,
            bucket_exports=settings.SUPABASE_BUCKET_EXPORTS,
            signed_url_ttl=settings.SUPABASE_SIGNED_URL_TTL,
            local_temp_root=settings.LOCAL_STORAGE_PATH,
        )
    if backend in {"r2", "s3"}:
        return S3StorageProvider(
            bucket_name=settings.R2_BUCKET_NAME,
            endpoint_url=settings.R2_ENDPOINT_URL,
            access_key_id=settings.R2_ACCESS_KEY_ID,
            secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        )
    return LocalStorageProvider(root_dir=settings.LOCAL_STORAGE_PATH)
