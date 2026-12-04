import json
from pathlib import Path
from typing import Any, Literal
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.brand_asset_analysis import BrandAssetAnalysis
from app.models.media_asset import MediaAsset
from app.services.audio.music_analysis_service import compute_file_fingerprint
from app.services.storage.base import StorageProvider

logger = get_logger(__name__)

_BATCH_SIZE = 8


class _GeminiAssetInsight(BaseModel):
    asset_id: str = Field(description="Exact asset_id from the batch.")
    summary: str = Field(description="Factual description of what is visible in the asset.")
    is_screenshot: bool = Field(
        default=False,
        description="True if asset shows a website, app dashboard, or UI screenshot.",
    )
    visible_ui_elements: list[str] = Field(
        default_factory=list,
        description="Only UI labels or elements actually visible; never fabricate.",
    )
    dominant_subject: str = Field(
        default="", description="Primary subject or focal area."
    )
    recommended_motion: Literal[
        "zoom_in",
        "zoom_out",
        "pan_left",
        "pan_right",
        "pan_up",
        "pan_down",
        "ken_burns",
        "zoom_punch",
        "static_hold",
        "logo_reveal",
        "screenshot_feature_zoom",
    ] = "zoom_in"


class _GeminiBrandBatchResponse(BaseModel):
    brand_visual_language: str = Field(
        default="", description="Observed visual style and color palette."
    )
    assets: list[_GeminiAssetInsight] = Field(default_factory=list)


class BrandAssetAnalyzer:
    """
    Analyzes brand/product/screenshot image assets in bounded thumbnail batches,
    caching results in BrandAssetAnalysis by file fingerprint + asset_role.
    """

    def analyze_image_assets(
        self,
        *,
        db: Session,
        project_id: str,
        assets: list[MediaAsset],
        storage: StorageProvider,
        product_context: str = "",
        force: bool = False,
    ) -> dict[str, dict[str, Any]]:
        image_assets = [a for a in assets if a.content_type.startswith("image/")]
        results: dict[str, dict[str, Any]] = {}
        to_analyze: list[tuple[MediaAsset, str, bytes]] = []

        for asset in image_assets:
            thumb_or_src = (
                storage.get_file_path(asset.thumbnail_key)
                if asset.thumbnail_key
                else storage.get_file_path(asset.storage_key)
            )
            if not thumb_or_src.is_file():
                continue

            fp = compute_file_fingerprint(thumb_or_src)
            if not force:
                cached = db.scalar(
                    select(BrandAssetAnalysis)
                    .where(
                        BrandAssetAnalysis.asset_id == asset.id,
                        BrandAssetAnalysis.asset_fingerprint == fp,
                        BrandAssetAnalysis.asset_role == (asset.asset_role or "other"),
                    )
                    .order_by(BrandAssetAnalysis.created_at.desc())
                    .limit(1)
                )
                if cached is not None and cached.analysis_json:
                    results[asset.id] = cached.analysis_json
                    continue

            img_bytes = thumb_or_src.read_bytes()
            if img_bytes:
                to_analyze.append((asset, fp, img_bytes))

        if not to_analyze:
            return results

        settings = get_settings()
        # Process in bounded batches (<= 8 lightweight thumbnails per Gemini call)
        for i in range(0, len(to_analyze), _BATCH_SIZE):
            batch = to_analyze[i : i + _BATCH_SIZE]
            batch_out = self._call_gemini_batch(
                batch=batch,
                product_context=product_context,
                model_name=settings.GEMINI_MODEL,
            )
            by_id = {item.asset_id: item for item in batch_out.assets}
            for asset, fp, _bytes in batch:
                insight = by_id.get(asset.id)
                payload = (
                    insight.model_dump()
                    if insight is not None
                    else {
                        "asset_id": asset.id,
                        "summary": f"{asset.asset_role or 'other'}: {asset.original_filename}",
                        "is_screenshot": "screenshot" in (asset.asset_role or ""),
                        "visible_ui_elements": [],
                        "dominant_subject": asset.original_filename,
                        "recommended_motion": (
                            "logo_reveal"
                            if asset.asset_role == "brand_logo"
                            else (
                                "screenshot_feature_zoom"
                                if "screenshot" in (asset.asset_role or "")
                                else "zoom_in"
                            )
                        ),
                    }
                )
                payload["brand_visual_language"] = batch_out.brand_visual_language
                record = BrandAssetAnalysis(
                    project_id=project_id,
                    asset_id=asset.id,
                    asset_fingerprint=fp,
                    asset_role=asset.asset_role or "other",
                    analysis_json=payload,
                    model_used=settings.GEMINI_MODEL,
                )
                db.add(record)
                results[asset.id] = payload
            db.commit()

        return results

    def _call_gemini_batch(
        self,
        *,
        batch: list[tuple[MediaAsset, str, bytes]],
        product_context: str,
        model_name: str,
    ) -> _GeminiBrandBatchResponse:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured. Add it to backend/.env to analyze brand assets.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        manifest = [
            {
                "asset_id": asset.id,
                "filename": asset.original_filename,
                "asset_role": asset.asset_role or "other",
            }
            for asset, _fp, _b in batch
        ]
        prompt_text = (
            "You are the ClipGemini Brand Asset Analyzer.\n"
            f"Product/Brand Context: {product_context or 'Not provided'}\n"
            f"Assets in order: {json.dumps(manifest)}\n\n"
            "Inspect each thumbnail image in order and return factual structured insights.\n"
            "Rules:\n"
            "1. Only describe what is actually visible. NEVER invent statistics, testimonials, or features.\n"
            "2. Mark is_screenshot=true for website/dashboard/feature UI screenshots.\n"
            "3. Recommend an appropriate motion effect from the schema enum."
        )

        contents: list[Any] = [prompt_text]
        for _asset, _fp, img_bytes in batch:
            contents.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))

        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_GeminiBrandBatchResponse,
                    temperature=0.2,
                ),
            )
            return _GeminiBrandBatchResponse.model_validate_json(response.text or "")
        except genai_errors.APIError as exc:
            raise AppException(
                f"Brand asset Gemini error: {exc}",
                status_code=502,
                error_code="gemini_api_error",
            ) from exc
        except Exception as exc:
            raise AppException(
                f"Brand asset analyzer returned invalid output: {exc}",
                status_code=502,
                error_code="invalid_brand_analysis",
            ) from exc
