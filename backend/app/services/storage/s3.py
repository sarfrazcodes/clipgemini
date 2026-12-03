from pathlib import Path
from typing import BinaryIO

from app.core.exceptions import StorageError
from app.services.storage.base import StorageCategory, StorageProvider


class S3StorageProvider(StorageProvider):
    """Adapter placeholder for Cloudflare R2 / AWS S3-compatible object storage."""

    def __init__(
        self,
        bucket_name: str,
        endpoint_url: str,
        access_key_id: str,
        secret_access_key: str,
    ) -> None:
        self.bucket_name = bucket_name
        self.endpoint_url = endpoint_url
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key

    def save_file(
        self,
        category: StorageCategory,
        relative_key: str,
        data: BinaryIO | bytes,
    ) -> str:
        raise StorageError("S3/R2 storage adapter is not configured in Task 003.")

    def allocate_temp_path(self, relative_key: str) -> Path:
        raise StorageError("S3/R2 storage adapter is not configured in Task 003.")

    def promote_temp_file(
        self,
        temp_path: Path,
        category: StorageCategory,
        relative_key: str,
    ) -> str:
        raise StorageError("S3/R2 storage adapter is not configured in Task 003.")

    def get_file_path(self, storage_key: str) -> Path:
        raise StorageError("S3/R2 storage adapter is not configured in Task 001.")

    def exists(self, storage_key: str) -> bool:
        raise StorageError("S3/R2 storage adapter is not configured in Task 001.")

    def delete_file(self, storage_key: str) -> None:
        raise StorageError("S3/R2 storage adapter is not configured in Task 001.")

    def cleanup_temporary(self, project_id: str | None = None) -> int:
        raise StorageError("S3/R2 storage adapter is not configured in Task 001.")
