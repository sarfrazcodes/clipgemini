from typing import Literal
from pydantic import BaseModel, Field

from app.schemas.editing_plan import EditingPlanRead


class AutoEditAudioSettings(BaseModel):
    background_music_volume: float = Field(default=0.35, ge=0.0, le=1.0)
    original_audio_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    mute_original_audio: bool = False
    preserve_speech: bool = True
    duck_under_speech: bool = True
    fade_in_seconds: float = Field(default=0.5, ge=0.0, le=10.0)
    fade_out_seconds: float = Field(default=1.0, ge=0.0, le=10.0)
    start_offset_seconds: float = Field(default=0.0, ge=0.0)
    loop_to_fit: bool = False


class AutoEditRequest(BaseModel):
    """One-click AI Auto Edit Director request."""

    prompt: str = Field(min_length=3, max_length=4000)
    video_asset_ids: list[str] = Field(min_length=1)
    soundtrack_asset_id: str | None = None
    target_duration_seconds: float = Field(default=30.0, ge=3.0, le=600.0)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] = "9:16"
    editing_style: str = Field(default="viral", min_length=1, max_length=100)
    transition_intensity: Literal["minimal", "balanced", "dynamic"] = "balanced"
    beat_sync_enabled: bool = True
    beat_sync_strength: Literal["loose", "balanced", "strict"] = "balanced"
    caption_style: Literal["off", "classic", "bold", "karaoke", "minimal", "pop"] = "bold"
    caption_script: Literal["auto", "original", "roman"] = "auto"
    audio: AutoEditAudioSettings = Field(default_factory=AutoEditAudioSettings)
    auto_render: bool = False


class AutoEditResponse(BaseModel):
    plan: EditingPlanRead
    render_job_id: str | None = None
    beat_sync_applied: bool = False
    synced_cut_count: int = 0
    music_confidence: float | None = None
    notices: list[str] = Field(default_factory=list)
