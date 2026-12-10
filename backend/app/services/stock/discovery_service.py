from pathlib import Path
import time
from typing import Any
import uuid

from google import genai
from google.genai import types
import httpx
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.core.security import sanitize_filename
from app.models.media_asset import MediaAsset
from app.models.stock_media import StockMediaRecord
from app.models.transcription import TranscriptionStatus
from app.schemas.stock_media import (
    StockCandidateItem,
    StockCreditsManifestResponse,
    StockMediaRecordRead,
    StockProviderStatus,
    StockQuerySuggestion,
    StockSearchResponse,
)
from app.services.project_service import get_project_or_404
from app.services.stock.base import (
    OpenverseStockProvider,
    PexelsStockProvider,
    PixabayStockProvider,
    StockMediaProvider,
    WikimediaCommonsStockProvider,
)
from app.services.storage.base import StorageCategory, StorageProvider
from app.services.transcription_service import get_latest_transcription
from app.services.video.ffmpeg_analyzer import FFmpegVideoAnalyzer

logger = get_logger(__name__)

# In-memory TTL search cache keyed by (providers, query, media_type, orientation, limit)
_SEARCH_CACHE: dict[tuple[str, str, str, str, int], tuple[float, StockSearchResponse]] = {}


class _QuerySuggestionList(BaseModel):
    queries: list[StockQuerySuggestion] = Field(default_factory=list)


class StockMediaDiscoveryService:
    """Discovers licensed external B-roll photos/videos and persists provenance & downloads."""

    def __init__(self, providers: list[StockMediaProvider] | None = None) -> None:
        self.providers: list[StockMediaProvider] = providers or [
            PixabayStockProvider(),
            OpenverseStockProvider(),
            WikimediaCommonsStockProvider(),
            PexelsStockProvider(),
        ]

    def list_provider_statuses(self) -> list[StockProviderStatus]:
        return [p.status() for p in self.providers]

    def suggest_queries(
        self,
        *,
        db: Session,
        project_id: str,
        user_prompt: str = "",
        max_queries: int = 6,
    ) -> list[StockQuerySuggestion]:
        get_project_or_404(db, project_id)
        settings = get_settings()

        assets = list(
            db.scalars(
                select(MediaAsset).where(
                    MediaAsset.project_id == project_id,
                    MediaAsset.asset_role != "reference_reel",
                )
            ).all()
        )
        transcripts: list[str] = []
        for a in assets:
            tr = get_latest_transcription(db, a.id)
            if tr and tr.status == TranscriptionStatus.COMPLETED.value and (tr.full_text or tr.romanized_text):
                transcripts.append((tr.romanized_text or tr.full_text or "")[:800])

        if not settings.GEMINI_API_KEY.strip():
            # Deterministic fallback query extraction without fabricating search results
            seed = (user_prompt or " ".join(transcripts) or "cinematic technology nature b-roll").strip()
            words = [w.strip(",.!?") for w in seed.split() if len(w.strip(",.!?")) > 3][:8]
            phrase = " ".join(words[:3]) or "modern workflow b-roll"
            return [
                StockQuerySuggestion(
                    query=phrase,
                    media_type="video",
                    orientation="portrait",
                    timeline_purpose="Supporting visual for opening narrative",
                )
            ]

        prompt = (
            "Generate specific, visually descriptive stock media search queries (B-roll videos and photos) "
            "to enhance this video project. Focus on concrete subjects, actions, camera perspectives, and scenes.\n"
            "Do NOT request generic words alone; tailor queries to the spoken story and instructions.\n\n"
            f"User instructions: {user_prompt or 'Create a cohesive engaging reel'}\n"
            f"Spoken dialogue transcripts: {' | '.join(transcripts) or 'None'}\n"
            f"Max queries: {max_queries}."
        )
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        try:
            resp = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_QuerySuggestionList,
                    temperature=0.35,
                ),
            )
            parsed = _QuerySuggestionList.model_validate_json((resp.text or "").strip())
            return parsed.queries[:max_queries]
        except Exception as exc:
            logger.warning("Gemini stock query suggestion failed: %s", exc)
            raise AppException(
                f"Failed to generate stock search queries: {exc}",
                status_code=502,
                error_code="stock_query_suggestion_failed",
            ) from exc

    def search(
        self,
        *,
        query: str,
        media_type: str = "all",
        orientation: str = "all",
        providers_filter: list[str] | None = None,
        limit: int = 12,
    ) -> StockSearchResponse:
        settings = get_settings()
        clean_q = query.strip()
        target_providers = [
            p
            for p in self.providers
            if not providers_filter or p.name in providers_filter
        ]
        cache_key = (
            ",".join(sorted(p.name for p in target_providers)),
            clean_q.lower(),
            media_type,
            orientation,
            limit,
        )
        now = time.monotonic()
        cached_entry = _SEARCH_CACHE.get(cache_key)
        if cached_entry and (now - cached_entry[0]) < settings.STOCK_SEARCH_CACHE_TTL_SECONDS:
            resp_copy = cached_entry[1].model_copy(deep=True)
            resp_copy.cached = True
            return resp_copy

        results: list[StockCandidateItem] = []
        providers_used: list[str] = []
        unconfigured: list[str] = []
        warnings: list[str] = []

        for prov in target_providers:
            if not prov.is_configured():
                unconfigured.append(prov.name)
                continue
            try:
                found = prov.search(
                    query=clean_q,
                    media_type=media_type,
                    orientation=orientation,
                    limit=limit,
                )
                providers_used.append(prov.name)
                results.extend(found)
            except Exception as exc:
                logger.warning("Stock provider %s search failed: %s", prov.name, exc)
                warnings.append(f"{prov.name}: {exc}")

        response = StockSearchResponse(
            query=clean_q,
            cached=False,
            results=results[: limit * max(1, len(providers_used))],
            providers_used=providers_used,
            unconfigured_providers=unconfigured,
            provider_warnings=warnings,
        )
        if results:
            _SEARCH_CACHE[cache_key] = (now, response.model_copy(deep=True))
        return response

    def select_and_download(
        self,
        *,
        db: Session,
        project_id: str,
        candidate: StockCandidateItem,
        storage: StorageProvider,
        asset_role: str = "stock_media",
    ) -> tuple[MediaAsset, StockMediaRecord]:
        get_project_or_404(db, project_id)
        settings = get_settings()

        if not candidate.download_url.startswith(("https://", "http://")):
            raise ValidationError("Stock candidate download URL must be valid HTTP/HTTPS.")

        # Reuse if the same provider asset was already imported into this project
        existing_rec = db.scalar(
            select(StockMediaRecord).where(
                StockMediaRecord.project_id == project_id,
                StockMediaRecord.provider == candidate.provider,
                StockMediaRecord.provider_asset_id == candidate.provider_asset_id,
            )
        )
        if existing_rec and existing_rec.asset_id:
            existing_asset = db.get(MediaAsset, existing_rec.asset_id)
            if existing_asset is not None:
                return existing_asset, existing_rec

        existing_bytes = db.scalar(
            select(func.coalesce(func.sum(MediaAsset.file_size_bytes), 0)).where(
                MediaAsset.project_id == project_id
            )
        ) or 0

        if (
            candidate.estimated_size_bytes
            and candidate.estimated_size_bytes > settings.max_video_size_bytes
        ):
            raise AppException(
                f"Selected stock asset exceeds max single-file limit ({settings.MAX_VIDEO_SIZE_MB} MB).",
                status_code=413,
                error_code="stock_file_too_large",
            )

        asset_id = str(uuid.uuid4())
        ext = ".mp4" if candidate.media_type == "video" else ".jpg"
        temp_media = storage.allocate_temp_path(f"{project_id}/{asset_id}_stock{ext}")
        temp_thumb = storage.allocate_temp_path(f"{project_id}/{asset_id}_stock_thumb.jpg")
        promoted_key: str | None = None
        promoted_thumb: str | None = None

        try:
            headers = {"User-Agent": settings.WIKIMEDIA_USER_AGENT}
            total_bytes = 0
            with httpx.Client(timeout=60.0, follow_redirects=True, headers=headers) as client:
                with client.stream("GET", candidate.download_url) as r:
                    r.raise_for_status()
                    ctype = r.headers.get("content-type", "")
                    if "png" in ctype:
                        ext = ".png"
                    elif "webm" in ctype:
                        ext = ".webm"
                    elif "webp" in ctype:
                        ext = ".webp"
                    with temp_media.open("wb") as out:
                        for chunk in r.iter_bytes(chunk_size=131072):
                            total_bytes += len(chunk)
                            if total_bytes > settings.max_video_size_bytes:
                                raise AppException(
                                    f"Downloaded stock file exceeds max limit of {settings.MAX_VIDEO_SIZE_MB} MB.",
                                    status_code=413,
                                    error_code="stock_file_too_large",
                                )
                            if existing_bytes + total_bytes > settings.max_project_storage_bytes:
                                raise AppException(
                                    f"Project storage quota ({settings.MAX_PROJECT_STORAGE_MB} MB) would be exceeded.",
                                    status_code=400,
                                    error_code="project_storage_limit_reached",
                                )
                            out.write(chunk)

            if total_bytes == 0:
                raise ValidationError("Downloaded stock media was empty.")

            analyzer = FFmpegVideoAnalyzer()
            meta = analyzer.probe_any_media(temp_media)

            promoted_key = storage.promote_temp_file(
                temp_media,
                StorageCategory.UPLOADS,
                f"{project_id}/{asset_id}{ext}",
            )
            try:
                local_path = storage.get_file_path(promoted_key)
                thumb_ts = min(1.0, (meta.get("duration_seconds") or 0.0) * 0.25) if candidate.media_type == "video" else 0.0
                analyzer.generate_thumbnail(local_path, temp_thumb, thumb_ts)
                promoted_thumb = storage.promote_temp_file(
                    temp_thumb,
                    StorageCategory.THUMBNAILS,
                    f"{project_id}/{asset_id}.jpg",
                )
            except Exception as exc:
                logger.warning("Stock thumbnail skipped: %s", exc)

            safe_name = sanitize_filename(
                f"{candidate.provider}_{candidate.provider_asset_id}_{candidate.title[:40]}{ext}"
            )
            asset = MediaAsset(
                id=asset_id,
                project_id=project_id,
                original_filename=safe_name,
                storage_key=promoted_key,
                thumbnail_key=promoted_thumb,
                content_type=meta["detected_mime_type"],
                file_size_bytes=total_bytes,
                duration_seconds=meta.get("duration_seconds") or candidate.duration_seconds,
                width=meta.get("width") or candidate.width,
                height=meta.get("height") or candidate.height,
                frame_rate=meta.get("frame_rate"),
                video_codec=meta.get("video_codec"),
                audio_codec=meta.get("audio_codec"),
                container_format=meta.get("container_format"),
                upload_status="completed",
                asset_role=asset_role or "stock_media",
                metadata_json={
                    **meta,
                    "stock_provider": candidate.provider,
                    "stock_license": candidate.license_name,
                    "stock_creator": candidate.creator,
                    "stock_source_url": candidate.source_url,
                },
            )
            db.add(asset)
            db.flush()

            rec = StockMediaRecord(
                project_id=project_id,
                asset_id=asset.id,
                provider=candidate.provider,
                provider_asset_id=candidate.provider_asset_id,
                creator=candidate.creator,
                source_url=candidate.source_url,
                original_media_url=candidate.download_url,
                license_name=candidate.license_name,
                license_url=candidate.license_url,
                attribution_requirements=candidate.attribution_requirements,
                selected_variant=candidate.selected_variant,
                media_type=candidate.media_type,
                query_used=candidate.query_used,
                width=asset.width,
                height=asset.height,
                duration_seconds=asset.duration_seconds,
            )
            db.add(rec)
            db.commit()
            db.refresh(asset)
            db.refresh(rec)
            return asset, rec
        except Exception as exc:
            db.rollback()
            if promoted_key:
                storage.delete_file(promoted_key)
            if promoted_thumb:
                storage.delete_file(promoted_thumb)
            if isinstance(exc, AppException):
                raise
            raise AppException(
                f"Failed to download stock asset from {candidate.provider}: {exc}",
                status_code=502,
                error_code="stock_download_failed",
            ) from exc
        finally:
            temp_media.unlink(missing_ok=True)
            temp_thumb.unlink(missing_ok=True)

    def get_credits_manifest(
        self, db: Session, project_id: str
    ) -> StockCreditsManifestResponse:
        get_project_or_404(db, project_id)
        rows = list(
            db.scalars(
                select(StockMediaRecord)
                .where(StockMediaRecord.project_id == project_id)
                .order_by(StockMediaRecord.downloaded_at.desc())
            ).all()
        )
        return StockCreditsManifestResponse(
            project_id=project_id,
            total_external_assets=len(rows),
            credits=[
                StockMediaRecordRead(
                    id=r.id,
                    project_id=r.project_id,
                    asset_id=r.asset_id,
                    provider=r.provider,
                    provider_asset_id=r.provider_asset_id,
                    creator=r.creator,
                    source_url=r.source_url,
                    original_media_url=r.original_media_url,
                    license_name=r.license_name,
                    license_url=r.license_url,
                    attribution_requirements=r.attribution_requirements,
                    selected_variant=r.selected_variant,
                    media_type=r.media_type,
                    query_used=r.query_used,
                    width=r.width,
                    height=r.height,
                    duration_seconds=r.duration_seconds,
                    downloaded_at=r.downloaded_at,
                )
                for r in rows
            ],
        )
