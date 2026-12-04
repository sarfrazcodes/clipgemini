import mimetypes
from pathlib import Path
import shutil
import time
from typing import BinaryIO

import httpx

from app.core.exceptions import AppException, NotFoundError
from app.core.logging import get_logger
from app.services.storage.base import StorageCategory, StorageProvider

logger = get_logger(__name__)


class SupabaseStorageProvider(StorageProvider):
    """
    Server-side Supabase Storage provider using private buckets:
    - clipgemini-originals (uploads)
    - clipgemini-derived (thumbnails & generated audio)
    - clipgemini-exports (final rendered MP4s)
    """

    def __init__(
        self,
        *,
        supabase_url: str,
        secret_key: str,
        bucket_originals: str = "clipgemini-originals",
        bucket_derived: str = "clipgemini-derived",
        bucket_exports: str = "clipgemini-exports",
        signed_url_ttl: int = 3600,
        local_temp_root: str | Path = "../storage",
    ) -> None:
        if not supabase_url.strip() or not secret_key.strip():
            raise AppException(
                "STORAGE_BACKEND=supabase requires SUPABASE_URL and SUPABASE_SECRET_KEY in backend/.env.",
                status_code=500,
                error_code="supabase_credentials_missing",
            )
        self.base_url = supabase_url.rstrip("/")
        self.secret_key = secret_key.strip()
        self.buckets = {
            StorageCategory.UPLOADS: bucket_originals,
            StorageCategory.THUMBNAILS: bucket_derived,
            StorageCategory.EXPORTS: bucket_exports,
        }
        self.signed_url_ttl = signed_url_ttl
        self.root_dir = Path(local_temp_root).resolve()
        self.temp_dir = self.root_dir / "temporary"
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.headers = {
            "Authorization": f"Bearer {self.secret_key}",
            "apikey": self.secret_key,
        }

    def _bucket_and_path(self, storage_key: str) -> tuple[str, str]:
        if ":" in storage_key:
            bucket, obj_path = storage_key.split(":", 1)
            return bucket, obj_path.lstrip("/")
        if storage_key.startswith("thumbnails/"):
            return self.buckets[StorageCategory.THUMBNAILS], "derived/" + storage_key[len("thumbnails/") :]
        if storage_key.startswith("exports/"):
            return self.buckets[StorageCategory.EXPORTS], "exports/" + storage_key[len("exports/") :]
        rel = storage_key[len("uploads/") :] if storage_key.startswith("uploads/") else storage_key
        return self.buckets[StorageCategory.UPLOADS], f"originals/{rel}"

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        content: bytes | None = None,
        json_body: dict | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 120.0,
    ) -> httpx.Response:
        merged_headers = {**self.headers, **(headers or {})}
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.request(
                        method,
                        url,
                        content=content,
                        json=json_body,
                        headers=merged_headers,
                    )
                if resp.status_code in (502, 503, 504) and attempt < 2:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                return resp
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.4 * (attempt + 1))
                    continue
        raise AppException(
            f"Supabase Storage request failed: {last_exc}",
            status_code=503,
            error_code="supabase_storage_unreachable",
        )

    def ensure_private_buckets(self) -> list[str]:
        """Create required private buckets if they do not exist."""
        created: list[str] = []
        for bucket in set(self.buckets.values()):
            resp = self._request_with_retry(
                "GET", f"{self.base_url}/storage/v1/bucket/{bucket}", timeout=15.0
            )
            if resp.status_code == 200:
                continue
            cr = self._request_with_retry(
                "POST",
                f"{self.base_url}/storage/v1/bucket",
                json_body={"id": bucket, "name": bucket, "public": False},
                timeout=15.0,
            )
            if cr.status_code in (200, 201):
                created.append(bucket)
            elif cr.status_code != 409:
                raise AppException(
                    f"Failed to create Supabase bucket '{bucket}': {cr.text[:200]}",
                    status_code=502,
                    error_code="supabase_bucket_error",
                )
        return created

    def check_health(self) -> bool:
        try:
            resp = self._request_with_retry(
                "GET", f"{self.base_url}/storage/v1/bucket", timeout=10.0
            )
            return resp.status_code == 200
        except Exception:
            return False

    def save_file(
        self,
        category: StorageCategory,
        relative_key: str,
        data: BinaryIO | bytes,
    ) -> str:
        raw = data if isinstance(data, (bytes, bytearray)) else data.read()
        bucket = self.buckets.get(category, self.buckets[StorageCategory.UPLOADS])
        prefix = "originals" if category == StorageCategory.UPLOADS else ("derived" if category == StorageCategory.THUMBNAILS else "exports")
        obj_path = f"{prefix}/{relative_key.lstrip('/')}"
        mime, _ = mimetypes.guess_type(obj_path)
        resp = self._request_with_retry(
            "POST",
            f"{self.base_url}/storage/v1/object/{bucket}/{obj_path}",
            content=bytes(raw),
            headers={"Content-Type": mime or "application/octet-stream", "x-upsert": "true"},
        )
        if resp.status_code not in (200, 201):
            raise AppException(
                f"Supabase Storage upload failed ({resp.status_code}): {resp.text[:240]}",
                status_code=502,
                error_code="supabase_upload_failed",
            )
        return f"{bucket}:{obj_path}"

    def allocate_temp_path(self, relative_key: str) -> Path:
        clean = relative_key.lstrip("/").replace("..", "_")
        target = (self.temp_dir / clean).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def promote_temp_file(
        self,
        temp_path: Path,
        category: StorageCategory,
        relative_key: str,
    ) -> str:
        with temp_path.open("rb") as f:
            key = self.save_file(category, relative_key, f)
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return key

    def get_file_path(self, storage_key: str) -> Path:
        bucket, obj_path = self._bucket_and_path(storage_key)
        cache_path = (self.temp_dir / "cache" / bucket / obj_path).resolve()
        if cache_path.is_file() and cache_path.stat().st_size > 0:
            return cache_path
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        resp = self._request_with_retry(
            "GET", f"{self.base_url}/storage/v1/object/{bucket}/{obj_path}"
        )
        if resp.status_code != 200:
            raise NotFoundError(f"Stored object '{storage_key}' not found in Supabase Storage.")
        cache_path.write_bytes(resp.content)
        return cache_path

    def get_signed_url(self, storage_key: str, ttl_seconds: int | None = None) -> str:
        bucket, obj_path = self._bucket_and_path(storage_key)
        ttl = ttl_seconds or self.signed_url_ttl
        resp = self._request_with_retry(
            "POST",
            f"{self.base_url}/storage/v1/object/sign/{bucket}/{obj_path}",
            json_body={"expiresIn": ttl},
            timeout=15.0,
        )
        if resp.status_code != 200:
            raise AppException(
                f"Failed to create Supabase signed URL: {resp.text[:200]}",
                status_code=502,
                error_code="supabase_sign_failed",
            )
        signed_path = resp.json().get("signedURL") or ""
        return f"{self.base_url}/storage/v1{signed_path}" if signed_path.startswith("/") else signed_path

    def exists(self, storage_key: str) -> bool:
        bucket, obj_path = self._bucket_and_path(storage_key)
        resp = self._request_with_retry(
            "HEAD", f"{self.base_url}/storage/v1/object/{bucket}/{obj_path}", timeout=10.0
        )
        return resp.status_code == 200

    def delete_file(self, storage_key: str) -> None:
        bucket, obj_path = self._bucket_and_path(storage_key)
        self._request_with_retry(
            "DELETE",
            f"{self.base_url}/storage/v1/object/{bucket}/{obj_path}",
            timeout=15.0,
        )
        cache_path = (self.temp_dir / "cache" / bucket / obj_path).resolve()
        if cache_path.is_file():
            cache_path.unlink(missing_ok=True)

    def cleanup_temporary(self, project_id: str | None = None) -> int:
        target = (self.temp_dir / project_id) if project_id else self.temp_dir
        if not target.exists():
            return 0
        count = sum(1 for p in target.rglob("*") if p.is_file())
        shutil.rmtree(target, ignore_errors=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        return count
