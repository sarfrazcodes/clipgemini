from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class StockProviderStatus(BaseModel):
    provider: str
    configured: bool
    supports_images: bool
    supports_videos: bool
    attribution_required: bool
    note: str


class StockQuerySuggestion(BaseModel):
    query: str
    media_type: Literal["video", "image"] = "video"
    orientation: Literal["portrait", "landscape", "square", "any"] = "any"
    timeline_purpose: str = ""
    target_duration_seconds: float = Field(default=4.0, ge=1.0, le=30.0)


class StockSuggestQueriesRequest(BaseModel):
    prompt: str = ""
    max_queries: int = Field(default=6, ge=1, le=12)


class StockSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    media_type: Literal["all", "video", "image"] = "all"
    orientation: Literal["all", "portrait", "landscape", "square"] = "all"
    providers: list[str] | None = None
    limit: int = Field(default=12, ge=1, le=30)


class StockCandidateItem(BaseModel):
    provider: str
    provider_asset_id: str
    media_type: Literal["video", "image"]
    title: str = ""
    creator: str = "Unknown"
    source_url: str = ""
    preview_url: str = ""
    download_url: str = ""
    selected_variant: str = "medium"
    width: int | None = None
    height: int | None = None
    orientation: Literal["portrait", "landscape", "square", "unknown"] = "unknown"
    duration_seconds: float | None = None
    estimated_size_bytes: int | None = None
    license_name: str = ""
    license_url: str = ""
    attribution_requirements: str = ""
    query_used: str = ""


class StockSearchResponse(BaseModel):
    query: str
    cached: bool = False
    results: list[StockCandidateItem] = Field(default_factory=list)
    providers_used: list[str] = Field(default_factory=list)
    unconfigured_providers: list[str] = Field(default_factory=list)
    provider_warnings: list[str] = Field(default_factory=list)


class StockSelectRequest(BaseModel):
    candidate: StockCandidateItem
    asset_role: str = "stock_media"


class StockMediaRecordRead(BaseModel):
    id: str
    project_id: str
    asset_id: str | None
    provider: str
    provider_asset_id: str
    creator: str
    source_url: str
    original_media_url: str
    license_name: str
    license_url: str
    attribution_requirements: str
    selected_variant: str
    media_type: str
    query_used: str
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None
    downloaded_at: datetime


class StockCreditsManifestResponse(BaseModel):
    project_id: str
    total_external_assets: int
    credits: list[StockMediaRecordRead]
