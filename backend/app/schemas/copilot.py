from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.editing_plan import CaptionPresetId, EditingPlanRead

CopilotOpType = Literal[
    "add_clip",
    "remove_clip",
    "reorder_clip",
    "trim_clip",
    "set_playback_speed",
    "set_clip_volume",
    "mute_clip",
    "add_captions_from_transcripts",
    "edit_caption",
    "set_caption_style",
    "set_aspect_ratio",
    "set_target_duration",
]


class CopilotOperation(BaseModel):
    """Canonical structured operation emitted by AI Copilot and validated before execution."""

    model_config = ConfigDict(extra="forbid")

    op: CopilotOpType = Field(description="Operation type to apply to the shared timeline.")
    clip_id: str | None = Field(
        default=None,
        description="Existing timeline clip ID for remove_clip, reorder_clip, trim_clip, set_playback_speed, set_clip_volume, or mute_clip.",
    )
    asset_id: str | None = Field(
        default=None,
        description="Existing project MediaAsset ID for add_clip.",
    )
    caption_id: str | None = Field(
        default=None,
        description="Existing caption_id for edit_caption.",
    )
    source_start_sec: float | None = Field(
        default=None,
        ge=0.0,
        description="Source video start timestamp in seconds (>= 0.0).",
    )
    source_end_sec: float | None = Field(
        default=None,
        ge=0.0,
        description="Source video end timestamp in seconds (> source_start_sec).",
    )
    new_sequence_index: int | None = Field(
        default=None,
        ge=0,
        description="Zero-based target index for reorder_clip.",
    )
    playback_speed: float | None = Field(
        default=None,
        ge=0.5,
        le=2.0,
        description="Playback speed multiplier between 0.5 and 2.0.",
    )
    volume: float | None = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description="Audio volume multiplier between 0.0 and 2.0.",
    )
    muted: bool | None = Field(
        default=None,
        description="Whether source audio is muted.",
    )
    text: str | None = Field(
        default=None,
        description="Updated caption text for edit_caption.",
    )
    style_id: CaptionPresetId | None = Field(
        default=None,
        description="Caption preset: classic, bold, karaoke, minimal, or pop.",
    )
    position: Literal["bottom", "center", "top"] | None = Field(
        default=None,
        description="Vertical caption position.",
    )
    font_size: int | None = Field(
        default=None,
        ge=18,
        le=120,
        description="Caption font size in pixels (18 to 120).",
    )
    aspect_ratio: Literal["9:16", "16:9", "1:1"] | None = Field(
        default=None,
        description="Target output aspect ratio.",
    )
    target_duration_seconds: float | None = Field(
        default=None,
        ge=1.0,
        le=600.0,
        description="Target output duration in seconds (1.0 to 600.0).",
    )


class CopilotChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    client_request_id: str | None = Field(default=None, max_length=64)


class CopilotMessageRead(BaseModel):
    id: str
    project_id: str
    role: str
    content: str
    operations: list[dict[str, Any]] = Field(default_factory=list)
    resulting_plan_version: int | None = None
    status: str
    error_message: str | None = None
    created_at: datetime


class CopilotChatResponse(BaseModel):
    assistant_message: CopilotMessageRead
    plan: EditingPlanRead | None = None
    applied_operations: list[CopilotOperation] = Field(default_factory=list)
    lifecycle_status: Literal["planned", "validated", "applied", "failed"] = "applied"
    correlation_id: str | None = None
    warnings: list[str] = Field(default_factory=list)
