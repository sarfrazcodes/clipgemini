from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

CreativeMode = Literal["brand_promo", "viral_reel"]


class ProjectCreativeBriefRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    creative_mode: CreativeMode = "viral_reel"
    project_purpose: str | None = None
    brand_name: str | None = None
    product_name: str | None = None
    product_description: str | None = None
    target_audience: str | None = None
    platform: str | None = None
    desired_duration: float | None = None
    aspect_ratio: str | None = None
    editing_style: str | None = None
    tone: str | None = None
    key_messages: list[str] = Field(default_factory=list)
    product_benefits: list[str] = Field(default_factory=list)
    call_to_action: str | None = None
    preferred_language: str | None = None
    caption_script: str | None = None
    voiceover_configuration: dict[str, Any] | None = None
    soundtrack_asset_id: str | None = None
    dialogue_asset_id: str | None = None
    transition_intensity: str | None = None
    beat_sync_strength: str | None = None
    additional_instructions: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectCreativeBriefUpdate(BaseModel):
    creative_mode: CreativeMode | None = None
    project_purpose: str | None = None
    brand_name: str | None = None
    product_name: str | None = None
    product_description: str | None = None
    target_audience: str | None = None
    platform: str | None = None
    desired_duration: float | None = Field(default=None, ge=3.0, le=600.0)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] | None = None
    editing_style: str | None = None
    tone: str | None = None
    key_messages: list[str] | None = None
    product_benefits: list[str] | None = None
    call_to_action: str | None = None
    preferred_language: str | None = None
    caption_script: Literal["auto", "original", "roman"] | None = None
    voiceover_configuration: dict[str, Any] | None = None
    soundtrack_asset_id: str | None = None
    dialogue_asset_id: str | None = None
    transition_intensity: Literal["minimal", "balanced", "dynamic"] | None = None
    beat_sync_strength: Literal["loose", "balanced", "strict"] | None = None
    additional_instructions: str | None = None


class CreativeModeUpdateRequest(BaseModel):
    creative_mode: CreativeMode
