from abc import ABC, abstractmethod
from enum import Enum
from pathlib import Path
from typing import BinaryIO


class StorageCategory(str, Enum):
    UPLOADS = "uploads"
    TEMPORARY = "temporary"
    THUMBNAILS = "thumbnails"
    EXPORTS = "exports"


class StorageProvider(ABC):
    """Abstract storage interface decoupling business logic from storage backends."""

    @abstractmethod
    def save_file(
        self,
        category: StorageCategory,
        relative_key: str,
        data: BinaryIO | bytes,
    ) -> str:
        """Persist a file and return its storage key."""

    @abstractmethod
    def allocate_temp_path(self, relative_key: str) -> Path:
        """Allocate a safe local temporary path for chunked streaming writes."""

    @abstractmethod
    def promote_temp_file(
        self,
        temp_path: Path,
        category: StorageCategory,
        relative_key: str,
    ) -> str:
        """Atomically move a validated temporary file into final storage and return its key."""

    @abstractmethod
    def get_file_path(self, storage_key: str) -> Path:
        """Resolve a local path for processing (or download to temporary cache in cloud)."""

    @abstractmethod
    def exists(self, storage_key: str) -> bool:
        """Check whether a file exists in storage."""

    @abstractmethod
    def delete_file(self, storage_key: str) -> None:
        """Delete a stored object if it exists."""

    @abstractmethod
    def cleanup_temporary(self, project_id: str | None = None) -> int:
        """Remove temporary processing files, optionally scoped to a project."""
