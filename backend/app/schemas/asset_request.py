from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class StudioAssetRequestCreate(BaseModel):
    requested_media_type: Literal["image", "video", "audio"]
    requested_asset_role: str = "other"
    title: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=2)
    detailed_description: str = ""
    recommended_content: str = ""
    required_or_optional: Literal["required", "optional"] = "optional"
    accepted_formats: list[str] = Field(default_factory=list)


class StudioAssetRequestFulfill(BaseModel):
    asset_ids: list[str] = Field(min_length=1)


class StudioAssetRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    conversation_id: str | None = None
    requested_media_type: str
    requested_asset_role: str
    title: str
    reason: str
    detailed_description: str
    recommended_content: str
    required_or_optional: str
    accepted_formats: list[str] = Field(default_factory=list)
    status: str
    fulfilled_asset_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
