from abc import ABC, abstractmethod
import html
import re
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger
from app.schemas.stock_media import StockCandidateItem, StockProviderStatus

logger = get_logger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str | None) -> str:
    if not text:
        return ""
    return html.unescape(_TAG_RE.sub("", text)).strip()


def _calc_orientation(width: int | None, height: int | None) -> str:
    if not width or not height:
        return "unknown"
    if height > width:
        return "portrait"
    if width == height:
        return "square"
    return "landscape"


class StockMediaProvider(ABC):
    """Official stock media provider abstraction with rate-limit-safe configuration."""

    name: str
    supports_images: bool = True
    supports_videos: bool = True
    attribution_required: bool = True

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def status(self) -> StockProviderStatus: ...

    @abstractmethod
    def search(
        self,
        *,
        query: str,
        media_type: str,
        orientation: str,
        limit: int,
    ) -> list[StockCandidateItem]: ...


class PixabayStockProvider(StockMediaProvider):
    name = "pixabay"
    attribution_required = False

    def is_configured(self) -> bool:
        return bool(get_settings().PIXABAY_API_KEY.strip())

    def status(self) -> StockProviderStatus:
        return StockProviderStatus(
            provider=self.name,
            configured=self.is_configured(),
            supports_images=True,
            supports_videos=True,
            attribution_required=False,
            note="Official Pixabay Content License API (set PIXABAY_API_KEY).",
        )

    def search(
        self,
        *,
        query: str,
        media_type: str,
        orientation: str,
        limit: int,
    ) -> list[StockCandidateItem]:
        key = get_settings().PIXABAY_API_KEY.strip()
        if not key:
            return []

        items: list[StockCandidateItem] = []
        pb_orientation = "vertical" if orientation == "portrait" else ("horizontal" if orientation == "landscape" else "all")
        with httpx.Client(timeout=15.0) as client:
            if media_type in ("all", "video"):
                r = client.get(
                    "https://pixabay.com/api/videos/",
                    params={
                        "key": key,
                        "q": query[:100],
                        "per_page": min(limit, 20),
                        "safesearch": "true",
                    },
                )
                r.raise_for_status()
                for hit in r.json().get("hits") or []:
                    videos = hit.get("videos") or {}
                    chosen_name, variant = self._pick_pixabay_video(videos)
                    if not variant or not variant.get("url"):
                        continue
                    w = variant.get("width")
                    h = variant.get("height")
                    orient = _calc_orientation(w, h)
                    if orientation != "all" and orient != orientation:
                        continue
                    items.append(
                        StockCandidateItem(
                            provider="pixabay",
                            provider_asset_id=str(hit.get("id")),
                            media_type="video",
                            title=str(hit.get("tags") or query),
                            creator=str(hit.get("user") or "Pixabay Contributor"),
                            source_url=str(hit.get("pageURL") or ""),
                            preview_url=str(variant.get("thumbnail") or variant.get("url")),
                            download_url=str(variant["url"]),
                            selected_variant=chosen_name,
                            width=w,
                            height=h,
                            orientation=orient,  # type: ignore[arg-type]
                            duration_seconds=float(hit.get("duration") or 0) or None,
                            estimated_size_bytes=variant.get("size"),
                            license_name="Pixabay Content License",
                            license_url="https://pixabay.com/service/license-summary/",
                            attribution_requirements="Pixabay Content License (attribution optional; do not imply endorsement).",
                            query_used=query,
                        )
                    )

            if media_type in ("all", "image"):
                r = client.get(
                    "https://pixabay.com/api/",
                    params={
                        "key": key,
                        "q": query[:100],
                        "orientation": pb_orientation,
                        "per_page": min(limit, 20),
                        "safesearch": "true",
                    },
                )
                r.raise_for_status()
                for hit in r.json().get("hits") or []:
                    url = hit.get("largeImageURL") or hit.get("webformatURL")
                    if not url:
                        continue
                    w = hit.get("imageWidth") or hit.get("webformatWidth")
                    h = hit.get("imageHeight") or hit.get("webformatHeight")
                    items.append(
                        StockCandidateItem(
                            provider="pixabay",
                            provider_asset_id=str(hit.get("id")),
                            media_type="image",
                            title=str(hit.get("tags") or query),
                            creator=str(hit.get("user") or "Pixabay Contributor"),
                            source_url=str(hit.get("pageURL") or ""),
                            preview_url=str(hit.get("webformatURL") or url),
                            download_url=str(url),
                            selected_variant="largeImageURL",
                            width=w,
                            height=h,
                            orientation=_calc_orientation(w, h),  # type: ignore[arg-type]
                            license_name="Pixabay Content License",
                            license_url="https://pixabay.com/service/license-summary/",
                            attribution_requirements="Pixabay Content License (attribution optional).",
                            query_used=query,
                        )
                    )
        return items[:limit]

    @staticmethod
    def _pick_pixabay_video(videos: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        for name in ("medium", "small", "tiny", "large"):
            v = videos.get(name)
            if isinstance(v, dict) and v.get("url"):
                return name, v
        return "unknown", None


class PexelsStockProvider(StockMediaProvider):
    name = "pexels"
    attribution_required = True

    def is_configured(self) -> bool:
        return bool(get_settings().PEXELS_API_KEY.strip())

    def status(self) -> StockProviderStatus:
        return StockProviderStatus(
            provider=self.name,
            configured=self.is_configured(),
            supports_images=True,
            supports_videos=True,
            attribution_required=True,
            note="Optional Pexels API (system functions fully without Pexels).",
        )

    def search(
        self,
        *,
        query: str,
        media_type: str,
        orientation: str,
        limit: int,
    ) -> list[StockCandidateItem]:
        key = get_settings().PEXELS_API_KEY.strip()
        if not key:
            return []
        headers = {"Authorization": key}
        params: dict[str, Any] = {"query": query[:100], "per_page": min(limit, 15)}
        if orientation != "all":
            params["orientation"] = orientation
        items: list[StockCandidateItem] = []

        with httpx.Client(timeout=15.0, headers=headers) as client:
            if media_type in ("all", "video"):
                r = client.get("https://api.pexels.com/videos/search", params=params)
                r.raise_for_status()
                for vid in r.json().get("videos") or []:
                    files = sorted(
                        vid.get("video_files") or [],
                        key=lambda vf: int(vf.get("width") or 99999),
                    )
                    # Prefer ~720p/1080p MP4 within Supabase limits
                    chosen = next(
                        (
                            vf
                            for vf in files
                            if vf.get("file_type") == "video/mp4"
                            and 480 <= int(vf.get("width") or 0) <= 1920
                        ),
                        files[0] if files else None,
                    )
                    if not chosen or not chosen.get("link"):
                        continue
                    w, h = chosen.get("width"), chosen.get("height")
                    user = (vid.get("user") or {}).get("name") or "Pexels Creator"
                    items.append(
                        StockCandidateItem(
                            provider="pexels",
                            provider_asset_id=str(vid.get("id")),
                            media_type="video",
                            title=query,
                            creator=str(user),
                            source_url=str(vid.get("url") or ""),
                            preview_url=str(vid.get("image") or ""),
                            download_url=str(chosen["link"]),
                            selected_variant=str(chosen.get("quality") or "hd"),
                            width=w,
                            height=h,
                            orientation=_calc_orientation(w, h),  # type: ignore[arg-type]
                            duration_seconds=float(vid.get("duration") or 0) or None,
                            license_name="Pexels License",
                            license_url="https://www.pexels.com/license/",
                            attribution_requirements=f"Video by {user} on Pexels",
                            query_used=query,
                        )
                    )

            if media_type in ("all", "image"):
                r = client.get("https://api.pexels.com/v1/search", params=params)
                r.raise_for_status()
                for photo in r.json().get("photos") or []:
                    src = photo.get("src") or {}
                    url = src.get("large2x") or src.get("large") or src.get("original")
                    if not url:
                        continue
                    w, h = photo.get("width"), photo.get("height")
                    photographer = photo.get("photographer") or "Pexels Creator"
                    items.append(
                        StockCandidateItem(
                            provider="pexels",
                            provider_asset_id=str(photo.get("id")),
                            media_type="image",
                            title=str(photo.get("alt") or query),
                            creator=str(photographer),
                            source_url=str(photo.get("url") or ""),
                            preview_url=str(src.get("medium") or url),
                            download_url=str(url),
                            selected_variant="large",
                            width=w,
                            height=h,
                            orientation=_calc_orientation(w, h),  # type: ignore[arg-type]
                            license_name="Pexels License",
                            license_url="https://www.pexels.com/license/",
                            attribution_requirements=f"Photo by {photographer} on Pexels",
                            query_used=query,
                        )
                    )
        return items[:limit]


class WikimediaCommonsStockProvider(StockMediaProvider):
    name = "wikimedia_commons"
    supports_images = True
    supports_videos = True
    attribution_required = True

    def is_configured(self) -> bool:
        return True  # Official open MediaWiki API (no secret key required; respects User-Agent)

    def status(self) -> StockProviderStatus:
        return StockProviderStatus(
            provider=self.name,
            configured=True,
            supports_images=True,
            supports_videos=True,
            attribution_required=True,
            note="Wikimedia Commons open API (always check individual CC/PD attribution).",
        )

    def search(
        self,
        *,
        query: str,
        media_type: str,
        orientation: str,
        limit: int,
    ) -> list[StockCandidateItem]:
        ua = get_settings().WIKIMEDIA_USER_AGENT
        items: list[StockCandidateItem] = []
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",  # File: namespace
            "gsrsearch": query[:120],
            "gsrlimit": str(min(limit * 2, 25)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1280",
        }
        with httpx.Client(timeout=15.0, headers={"User-Agent": ua}) as client:
            r = client.get("https://commons.wikimedia.org/w/api.php", params=params)
            r.raise_for_status()
            pages = (r.json().get("query") or {}).get("pages") or {}
            for page_id, page in pages.items():
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime") or "")
                is_img = mime in ("image/jpeg", "image/png", "image/webp")
                is_vid = mime in ("video/webm", "video/mp4")
                if not is_img and not is_vid:
                    continue
                mtype = "video" if is_vid else "image"
                if media_type != "all" and media_type != mtype:
                    continue

                extmeta = info.get("extmetadata") or {}
                lic_name = _strip_html((extmeta.get("LicenseShortName") or {}).get("value")) or "Wikimedia Commons License"
                lic_url = _strip_html((extmeta.get("LicenseUrl") or {}).get("value"))
                creator = _strip_html((extmeta.get("Artist") or {}).get("value")) or "Wikimedia Contributor"
                credit = _strip_html((extmeta.get("Credit") or {}).get("value"))

                # Exclude unclear/restricted licenses
                if any(bad in lic_name.lower() for bad in ("non-free", "fair use", "copyrighted")):
                    continue

                w = info.get("width")
                h = info.get("height")
                orient = _calc_orientation(w, h)
                if orientation != "all" and orient != orientation:
                    continue

                dl_url = info.get("thumburl") if (is_img and info.get("thumburl")) else info.get("url")
                if not dl_url:
                    continue

                attr_parts = [f"Author: {creator[:100]}", f"License: {lic_name}"]
                if credit:
                    attr_parts.append(credit[:120])

                items.append(
                    StockCandidateItem(
                        provider="wikimedia_commons",
                        provider_asset_id=str(page_id),
                        media_type=mtype,  # type: ignore[arg-type]
                        title=str(page.get("title") or query).replace("File:", "", 1),
                        creator=creator[:180],
                        source_url=str(info.get("descriptionurl") or ""),
                        preview_url=str(info.get("thumburl") or dl_url),
                        download_url=str(dl_url),
                        selected_variant="thumb_1280" if (is_img and info.get("thumburl")) else "original",
                        width=w,
                        height=h,
                        orientation=orient,  # type: ignore[arg-type]
                        duration_seconds=float(info.get("duration") or 0) or None if is_vid else None,
                        estimated_size_bytes=info.get("size"),
                        license_name=lic_name[:180],
                        license_url=lic_url[:500],
                        attribution_requirements=" | ".join(attr_parts),
                        query_used=query,
                    )
                )
        return items[:limit]


class OpenverseStockProvider(StockMediaProvider):
    """Official Openverse API v1 provider for Creative Commons / public domain images and audio."""

    name = "openverse"
    supports_images = True
    supports_videos = False
    attribution_required = True

    def is_configured(self) -> bool:
        return True  # Anonymous rate-limited v1 API available without paid credentials

    def status(self) -> StockProviderStatus:
        return StockProviderStatus(
            provider=self.name,
            configured=True,
            supports_images=True,
            supports_videos=False,
            attribution_required=True,
            note="Openverse API v1 (openly licensed CC/PD images; check non-commercial flags before commercial use).",
        )

    def search(
        self,
        *,
        query: str,
        media_type: str,
        orientation: str,
        limit: int,
    ) -> list[StockCandidateItem]:
        if media_type == "video":
            return []
        ua = get_settings().WIKIMEDIA_USER_AGENT
        items: list[StockCandidateItem] = []
        params: dict[str, str | int] = {
            "q": query[:140],
            "page_size": min(limit, 20),
            "mature": "false",
        }
        with httpx.Client(timeout=18.0, follow_redirects=True, headers={"User-Agent": ua}) as client:
            r = client.get("https://api.openverse.org/v1/images/", params=params)
            r.raise_for_status()
            for row in r.json().get("results") or []:
                dl_url = str(row.get("url") or "").strip()
                if not dl_url:
                    continue
                w, h = row.get("width"), row.get("height")
                orient = _calc_orientation(w, h)
                if orientation != "all" and orient != "unknown" and orient != orientation:
                    continue
                creator = str(row.get("creator") or "Openverse Contributor")[:180]
                lic = str(row.get("license") or "cc-by").upper()
                lic_ver = str(row.get("license_version") or "").strip()
                lic_label = f"{lic} {lic_ver}".strip()
                if "NC" in lic:
                    lic_label = f"{lic_label} (Non-Commercial)"
                lic_url = str(row.get("license_url") or "")[:500]
                attr = _strip_html(row.get("attribution")) or f"\"{row.get('title') or query}\" by {creator} ({lic_label})"
                items.append(
                    StockCandidateItem(
                        provider="openverse",
                        provider_asset_id=str(row.get("id") or ""),
                        media_type="image",
                        title=str(row.get("title") or query)[:200],
                        creator=creator,
                        source_url=str(row.get("foreign_landing_url") or dl_url),
                        preview_url=str(row.get("thumbnail") or dl_url),
                        download_url=dl_url,
                        selected_variant="openverse_default",
                        width=w,
                        height=h,
                        orientation=orient,  # type: ignore[arg-type]
                        estimated_size_bytes=row.get("filesize"),
                        license_name=lic_label[:180],
                        license_url=lic_url,
                        attribution_requirements=attr[:400],
                        query_used=query,
                    )
                )
        return items[:limit]
