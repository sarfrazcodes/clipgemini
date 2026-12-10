from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, computed_field

AssetRole = Literal[
    "brand_logo",
    "product_image",
    "website_screenshot",
    "feature_screenshot",
    "screen_recording",
    "product_demo",
    "source_footage",
    "raw_footage",
    "b_roll",
    "additional_broll",
    "character_image",
    "supporting_image",
    "dialogue",
    "narration",
    "voiceover",
    "soundtrack",
    "sound_effect",
    "reference_media",
    "reference_reel",
    "stock_media",
    "other",
]

ALLOWED_ASSET_ROLES: tuple[str, ...] = (
    "brand_logo",
    "product_image",
    "website_screenshot",
    "feature_screenshot",
    "screen_recording",
    "product_demo",
    "source_footage",
    "raw_footage",
    "b_roll",
    "additional_broll",
    "character_image",
    "supporting_image",
    "dialogue",
    "narration",
    "voiceover",
    "soundtrack",
    "sound_effect",
    "reference_media",
    "reference_reel",
    "stock_media",
    "other",
)


class MediaAssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    original_filename: str
    content_type: str
    file_size_bytes: int
    duration_seconds: float | None
    width: int | None
    height: int | None
    frame_rate: float | None
    video_codec: str | None
    audio_codec: str | None
    container_format: str | None
    upload_status: str
    asset_role: str = "other"
    thumbnail_key: str | None = None
    metadata_json: dict | None = None
    created_at: datetime

    @computed_field
    @property
    def orientation(self) -> str | None:
        if self.width and self.height:
            if self.height > self.width:
                return "portrait"
            if self.width == self.height:
                return "square"
            return "landscape"
        return None

    @computed_field
    @property
    def has_audio(self) -> bool:
        return bool(self.audio_codec) or self.content_type.startswith("audio/")

    @computed_field
    @property
    def media_type(self) -> str:
        if self.content_type.startswith("image/"):
            return "image"
        if self.content_type.startswith("audio/"):
            return "audio"
        return "video"

    @computed_field
    @property
    def resolution(self) -> str | None:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        return None

    @computed_field
    @property
    def has_thumbnail(self) -> bool:
        return bool(self.thumbnail_key)


class AssetRoleUpdateRequest(BaseModel):
    asset_role: AssetRole


class AssetReorderRequest(BaseModel):
    asset_ids: list[str]


class AssetCatalogueResponse(BaseModel):
    project_id: str
    total_count: int
    counts_by_type: dict[str, int]
    counts_by_role: dict[str, int]
    assets: list[MediaAssetRead]
