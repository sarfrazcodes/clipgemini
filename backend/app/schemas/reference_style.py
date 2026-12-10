from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class TransitionCountItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transition_type: str = Field(min_length=1)
    count: int = Field(default=0, ge=0)


class ReferenceShotSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: float = Field(ge=0.0)
    end_time: float = Field(ge=0.05)
    shot_type: str = "medium"
    camera_motion: str = "static"
    transition_in: str = "cut"
    text_tier: Literal["none", "small_label", "medium_explanatory", "large_headline", "caption"] = "none"
    visual_notes: str = ""

    @model_validator(mode="after")
    def validate_shot_range(self) -> "ReferenceShotSpec":
        if self.end_time <= self.start_time:
            raise ValueError("ReferenceShotSpec end_time must exceed start_time.")
        return self


class ReferenceEditingRhythm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    average_shot_duration_seconds: float = Field(default=2.0, ge=0.1)
    cuts_per_minute: float = Field(default=25.0, ge=0.0)
    fast_cut_sequences: list[str] = Field(default_factory=list)
    slow_cinematic_sections: list[str] = Field(default_factory=list)
    opening_hook_duration_seconds: float = Field(default=2.0, ge=0.0)
    buildup_and_payoff_structure: str = ""
    ending_structure: str = ""


class ReferenceCameraProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dominant_movements: list[str] = Field(default_factory=list)
    zoom_in_frequency: str = "moderate"
    zoom_out_frequency: str = "low"
    push_in_pull_back: bool = False
    pan_directions: list[str] = Field(default_factory=list)
    tracking_shots: bool = False
    handheld_shake: bool = False
    static_shots_ratio: float = Field(default=0.3, ge=0.0, le=1.0)
    speed_ramps_detected: bool = False
    motion_blur_usage: str = "subtle"


class ReferenceTypographyProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    font_style: str = "sans_bold"
    font_weight: str = "bold"
    text_position: str = "bottom_center"
    text_color: str = "#FFFFFF"
    text_background: str = "semi_transparent_pill"
    caption_placement: str = "lower_third"
    word_by_word_highlight: bool = False
    animated_text_entry: str = "pop"
    important_keyword_emphasis: bool = True
    line_break_style: str = "short_2_to_4_words"
    small_labels_usage: str = ""
    medium_explanatory_usage: str = ""
    large_headlines_usage: str = ""


class ReferenceVisualDesignProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    color_palette: list[str] = Field(default_factory=list)
    contrast: str = "high"
    brightness: str = "balanced"
    saturation: str = "vivid"
    composition_style: str = "center_subject"
    subject_position: str = "center"
    aspect_ratio: str = "9:16"
    overlays_or_graphics: list[str] = Field(default_factory=list)
    safe_zone_compliance: str = "standard_9_16_safe"


class ReferenceAudioPacingProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    music_intensity: str = "medium"
    estimated_bpm: float | None = None
    beat_driven_cuts: bool = True
    sound_effects_detected: list[str] = Field(default_factory=list)
    dialogue_present: bool = False
    silence_pauses_used: bool = False
    beat_drop_timestamps: list[float] = Field(default_factory=list)


class ReferenceStyleProfilePayload(BaseModel):
    """Structured style breakdown produced by Gemini + deterministic signal analysis."""

    model_config = ConfigDict(extra="forbid")

    editing_rhythm: ReferenceEditingRhythm = Field(default_factory=ReferenceEditingRhythm)
    camera_movement: ReferenceCameraProfile = Field(default_factory=ReferenceCameraProfile)
    transition_distribution: list[TransitionCountItem] = Field(default_factory=list)
    typography: ReferenceTypographyProfile = Field(default_factory=ReferenceTypographyProfile)
    visual_design: ReferenceVisualDesignProfile = Field(default_factory=ReferenceVisualDesignProfile)
    audio_pacing: ReferenceAudioPacingProfile = Field(default_factory=ReferenceAudioPacingProfile)
    hook_pattern: str = ""
    storytelling_structure: str = ""
    shots: list[ReferenceShotSpec] = Field(default_factory=list)
    representative_frame_timestamps: list[float] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    human_readable_summary: str = ""


class ReferenceStyleProfileRead(BaseModel):
    id: str
    project_id: str
    asset_id: str | None
    content_fingerprint: str
    status: str
    profile_json: dict[str, Any]
    human_summary: str
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class ReferenceReelStatusResponse(BaseModel):
    project_id: str
    reference_asset: dict[str, Any] | None = None
    style_profile: ReferenceStyleProfileRead | None = None
