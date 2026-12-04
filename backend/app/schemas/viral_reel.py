from typing import Literal
from pydantic import BaseModel, Field

from app.schemas.editing_plan import EditingPlanRead


class ViralReelRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] = "9:16"
    target_duration_seconds: float = Field(default=30.0, ge=5.0, le=300.0)
    editing_style: str = Field(default="cinematic", min_length=1, max_length=80)
    narrative_template: Literal[
        "auto",
        "dialogue_first",
        "music_buildup",
        "pure_music",
        "cinematic_story",
    ] = "auto"
    dialogue_asset_id: str | None = None
    soundtrack_asset_id: str | None = None
    manual_drop_sec: float | None = Field(default=None, ge=0.0)
    transition_intensity: Literal["subtle", "balanced", "dramatic"] = "balanced"
    beat_sync_enabled: bool = True
    beat_sync_strength: Literal["loose", "balanced", "strict"] = "balanced"
    reduced_flashing: bool = False
    caption_style: Literal["off", "classic", "bold", "karaoke", "minimal", "pop"] = "bold"
    caption_script: Literal["auto", "original", "roman"] = "roman"
    dialogue_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    background_music_volume: float = Field(default=0.65, ge=0.0, le=1.0)
    original_audio_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    mute_original_audio: bool = False
    duck_music_under_dialogue: bool = True
    auto_render: bool = False


class ViralReelResponse(BaseModel):
    plan: EditingPlanRead
    render_job_id: str | None = None
    narrative_structure: str = "dialogue_first"
    detected_bpm: float | None = None
    drop_timestamp_sec: float | None = None
    synced_cut_count: int = 0
    dialogue_duration_sec: float = 0.0
    notices: list[str] = Field(default_factory=list)
