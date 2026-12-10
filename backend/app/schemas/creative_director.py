from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.editing_plan import CaptionPresetId, EditingPlanRead

CREATIVE_DIRECTOR_SCHEMA_VERSION = "2.0"

PipelineRenderMode = Literal["ffmpeg", "hyperframes_hybrid"]
DirectorLifecycleStatus = Literal[
    "planned",
    "validated",
    "executing",
    "applied",
    "failed",
    "rendered",
    "verified",
]


class CreativeDirectorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=3, max_length=4000)
    mode: Literal["guided", "auto"] = "guided"
    aspect_ratio: Literal["9:16", "16:9", "1:1", "4:5"] = "9:16"
    target_duration_seconds: float = Field(default=30.0, ge=3.0, le=300.0)
    editing_style: str = "viral_reel"
    soundtrack_asset_id: str | None = None
    caption_style: CaptionPresetId | Literal["off"] = "bold"
    caption_script: Literal["auto", "original", "roman"] = "auto"
    allow_stock_media: bool = False
    use_reference_style: bool = True
    background_music_volume: float = Field(default=0.32, ge=0.0, le=1.0)
    original_audio_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    preserve_speech: bool = True
    duck_under_speech: bool = True
    pipeline_mode: PipelineRenderMode = "ffmpeg"


class DirectorSegmentDecision(BaseModel):
    """Canonical segment beat planned by AI Creative Director and validated strictly."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str = ""
    asset_id: str = Field(min_length=1)
    candidate_id: str = ""
    source_start_sec: float = Field(ge=0.0)
    source_end_sec: float = Field(ge=0.05)
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    track_type: Literal["V1", "V2"] = "V1"
    creative_purpose: str = "narrative_beat"
    dialogue_reference: str = ""
    broll_requirement: str = ""
    motion_recipe: str = "none"
    motion_effect: Literal[
        "static_hold",
        "zoom_in",
        "zoom_out",
        "push_in",
        "pull_back",
        "pan_left",
        "pan_right",
        "pan_up",
        "pan_down",
        "whip_pan",
        "ken_burns",
        "zoom_punch",
        "logo_reveal",
        "screenshot_feature_zoom",
    ] = "zoom_in"
    motion_intensity: float = Field(default=0.4, ge=0.0, le=1.0)
    transition_type: Literal[
        "cut",
        "cross_dissolve",
        "fade_through_black",
        "wipe_left",
        "slide_left",
        "slide_right",
        "circle_open",
        "radial",
        "flash_white",
        "flash_black",
        "zoom_transition",
        "whip_pan",
        "blur_transition",
        "glitch",
    ] = "cut"
    transition_duration_seconds: float = Field(default=0.0, ge=0.0, le=1.5)
    rationale: str = ""

    @model_validator(mode="after")
    def validate_segment_range(self) -> "DirectorSegmentDecision":
        if self.source_end_sec <= self.source_start_sec:
            raise ValueError(
                f"source_end_sec ({self.source_end_sec}) must be greater than source_start_sec ({self.source_start_sec})."
            )
        return self


class DirectorTextDecision(BaseModel):
    """Canonical hierarchy typography overlay emitted by AI Creative Director."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    start_time: float = Field(ge=0.0)
    end_time: float = Field(ge=0.1)
    text_role: Literal["headline", "supporting", "label"] = "headline"
    position: Literal["top", "center", "bottom"] = "top"
    text_color: str = "#FFFFFF"
    entry_animation: Literal["none", "fade", "pop", "slide_up"] = "pop"

    @model_validator(mode="after")
    def validate_time_range(self) -> "DirectorTextDecision":
        if self.end_time <= self.start_time:
            raise ValueError(
                f"end_time ({self.end_time}) must be greater than start_time ({self.start_time})."
            )
        return self


class DirectorOverlayGraphicDecision(BaseModel):
    """Motion graphic / UI card composition overlay linked to canonical timeline."""

    model_config = ConfigDict(extra="forbid")

    recipe_id: Literal[
        "floating_ui_card",
        "dashboard_showcase",
        "browser_window",
        "mobile_mockup",
        "stat_counter",
        "timeline_diagram",
        "news_card",
        "kinetic_headline",
    ] = "floating_ui_card"
    title: str = Field(min_length=1)
    subtitle: str = ""
    metric_value: str = ""
    start_time: float = Field(ge=0.0)
    end_time: float = Field(ge=0.2)
    position: Literal["top", "center", "bottom"] = "top"
    asset_id: str | None = None

    @model_validator(mode="after")
    def validate_overlay_range(self) -> "DirectorOverlayGraphicDecision":
        if self.end_time <= self.start_time:
            raise ValueError("Overlay end_time must exceed start_time.")
        return self


class CreativeDirectorGeminiOutput(BaseModel):
    """Canonical structured output shared by GenAI config, parser, director, and validator."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = CREATIVE_DIRECTOR_SCHEMA_VERSION
    plan_summary: str = Field(min_length=1)
    opening_strategy: str = Field(min_length=1)
    ending_strategy: str = Field(min_length=1)
    pacing: str = "dynamic"
    storytelling_notes: str = ""
    segments: list[DirectorSegmentDecision] = Field(min_length=1)
    text_overlays: list[DirectorTextDecision] = Field(default_factory=list)
    overlay_graphics: list[DirectorOverlayGraphicDecision] = Field(default_factory=list)


class CreativeDirectorResponse(BaseModel):
    project_id: str
    correlation_id: str = ""
    schema_version: str = CREATIVE_DIRECTOR_SCHEMA_VERSION
    lifecycle_status: DirectorLifecycleStatus = "applied"
    plan: EditingPlanRead
    mode: str
    reference_inspired: bool
    captions_generated_count: int = 0
    missing_transcript_asset_ids: list[str] = Field(default_factory=list)
    suggested_stock_queries: list[dict[str, Any]] = Field(default_factory=list)
    stock_assets_added: list[str] = Field(default_factory=list)
    credits_manifest: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
