from typing import Literal
from pydantic import BaseModel, Field

from app.schemas.editing_plan import (
    EditingPlanRead,
    PromoTypographyPreset,
)


class BrandPromoRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] = "16:9"
    target_duration_seconds: float = Field(default=30.0, ge=5.0, le=300.0)
    editing_style: str = Field(default="product_launch", min_length=1, max_length=80)
    typography_preset: PromoTypographyPreset = "premium_tech"
    animation_intensity: float = Field(default=0.45, ge=0.0, le=1.0)
    transition_intensity: Literal["minimal", "balanced", "dynamic"] = "balanced"
    voiceover_asset_id: str | None = None
    soundtrack_asset_id: str | None = None
    logo_asset_id: str | None = None
    voiceover_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    background_music_volume: float = Field(default=0.3, ge=0.0, le=1.0)
    duck_music_under_voiceover: bool = True
    mute_original_audio: bool = False
    auto_render: bool = False


class BrandPromoResponse(BaseModel):
    plan: EditingPlanRead
    render_job_id: str | None = None
    selected_asset_count: int = 0
    storyboard_scene_count: int = 0
    notices: list[str] = Field(default_factory=list)
