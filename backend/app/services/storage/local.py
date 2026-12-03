import os
import shutil
from pathlib import Path
from typing import BinaryIO

from app.core.exceptions import StorageError
from app.core.security import resolve_safe_path
from app.services.storage.base import StorageCategory, StorageProvider


class LocalStorageProvider(StorageProvider):
    """Local filesystem storage provider for development."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        for category in StorageCategory:
            (self.root_dir / category.value).mkdir(parents=True, exist_ok=True)

    def _build_key(self, category: StorageCategory, relative_key: str) -> str:
        clean_rel = relative_key.lstrip("/\\")
        return f"{category.value}/{clean_rel}"

    def save_file(
        self,
        category: StorageCategory,
        relative_key: str,
        data: BinaryIO | bytes,
    ) -> str:
        storage_key = self._build_key(category, relative_key)
        target = resolve_safe_path(self.root_dir, storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if isinstance(data, bytes):
                target.write_bytes(data)
            else:
                with target.open("wb") as out_file:
                    shutil.copyfileobj(data, out_file)
        except OSError as exc:
            raise StorageError(f"Failed to write file '{storage_key}': {exc}") from exc
        return storage_key

    def allocate_temp_path(self, relative_key: str) -> Path:
        temp_key = self._build_key(StorageCategory.TEMPORARY, relative_key)
        target = resolve_safe_path(self.root_dir, temp_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def promote_temp_file(
        self,
        temp_path: Path,
        category: StorageCategory,
        relative_key: str,
    ) -> str:
        storage_key = self._build_key(category, relative_key)
        target = resolve_safe_path(self.root_dir, storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(temp_path, target)
        except OSError:
            try:
                shutil.move(str(temp_path), str(target))
            except OSError as exc:
                raise StorageError(
                    f"Failed to promote temporary file to '{storage_key}': {exc}"
                ) from exc
        return storage_key

    def get_file_path(self, storage_key: str) -> Path:
        return resolve_safe_path(self.root_dir, storage_key)

    def exists(self, storage_key: str) -> bool:
        return resolve_safe_path(self.root_dir, storage_key).is_file()

    def delete_file(self, storage_key: str) -> None:
        target = resolve_safe_path(self.root_dir, storage_key)
        if target.is_file():
            target.unlink()

    def cleanup_temporary(self, project_id: str | None = None) -> int:
        temp_root = self.root_dir / StorageCategory.TEMPORARY.value
        scope = resolve_safe_path(temp_root, project_id) if project_id else temp_root
        if not scope.exists():
            return 0
        removed = 0
        for item in scope.rglob("*"):
            if item.is_file() and item.name != ".gitkeep":
                item.unlink()
                removed += 1
        return removed
