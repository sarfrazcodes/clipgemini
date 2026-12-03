from datetime import datetime
from typing import Literal
import uuid
from pydantic import BaseModel, Field, field_validator, model_validator

OUTPUT_PROFILES: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}

CaptionPresetId = Literal["classic", "bold", "karaoke", "minimal", "pop"]
TransitionType = Literal[
    "cut",
    "cross_dissolve",
    "fade_through_black",
    "wipe_left",
    "slide_left",
    "slide_right",
    "circle_open",
    "radial",
]
ALLOWED_TRANSITION_TYPES: tuple[str, ...] = (
    "cut",
    "cross_dissolve",
    "fade_through_black",
    "wipe_left",
    "slide_left",
    "slide_right",
    "circle_open",
    "radial",
)
SfxType = Literal["whoosh", "bass_drop", "riser", "impact", "pop"]


class SfxEventSpec(BaseModel):
    """Timed sound effect event mixed deterministically during FFmpeg render."""

    time_sec: float = Field(ge=0.0)
    sfx_type: SfxType = "whoosh"
    duration_sec: float = Field(default=0.45, ge=0.1, le=3.0)
    volume: float = Field(default=0.4, ge=0.0, le=1.5)
    label: str = ""


class ClipTransitionSpec(BaseModel):
    """Structured transition applied after a clip into the following clip."""

    type: TransitionType = "cut"
    duration_seconds: float = Field(default=0.0, ge=0.0, le=2.0)
    transition_alignment: Literal["center", "start", "end", "beat"] = "center"
    enabled: bool = True


class EditingPlanGenerateRequest(BaseModel):
    """User prompt and output configuration for generating an editing plan."""

    prompt: str = Field(min_length=3, max_length=4000)
    target_duration_seconds: float = Field(default=30.0, gt=1.0, le=600.0)
    aspect_ratio: Literal["9:16", "16:9", "1:1"] = "9:16"
    editing_style: str = Field(default="cinematic", min_length=1, max_length=100)

    @field_validator("prompt", "editing_style")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value cannot be empty.")
        return cleaned


class TimelineClipSpec(BaseModel):
    """A single validated clip segment in the timeline."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    sequence_index: int = Field(default=0, ge=0)
    candidate_id: str = ""
    asset_id: str
    original_filename: str = ""
    item_type: Literal["video", "image", "audio"] = "video"
    track_type: Literal["V1", "V2", "A1", "A2"] = "V1"
    source_start_sec: float = Field(ge=0.0)
    source_end_sec: float = Field(gt=0.0)
    clip_duration_seconds: float = Field(default=0.0, ge=0.0)
    timeline_start_sec: float = Field(default=0.0, ge=0.0)
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    selection_reason: str = ""
    transition_after: Literal["cut"] = "cut"
    transition: ClipTransitionSpec = Field(default_factory=ClipTransitionSpec)
    transition_in: Literal["none", "crossfade", "fade_black"] = "none"
    volume: float = Field(default=1.0, ge=0.0, le=2.0)
    muted: bool = False
    enabled: bool = True
    fit_mode: Literal["cover", "contain"] = "cover"

    @model_validator(mode="after")
    def validate_clip_bounds(self) -> "TimelineClipSpec":
        if self.source_end_sec <= self.source_start_sec:
            raise ValueError("source_end_sec must be greater than source_start_sec.")
        if self.clip_duration_seconds <= 0:
            self.clip_duration_seconds = round(
                (self.source_end_sec - self.source_start_sec) / self.playback_speed, 3
            )
        return self


class CaptionWordTiming(BaseModel):
    text: str
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)


class CaptionItemSpec(BaseModel):
    """Editable timeline caption item on the CC track."""

    caption_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    text: str = Field(min_length=1)
    original_text: str | None = None
    romanized_text: str | None = None
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    style_id: CaptionPresetId = "classic"
    position: Literal["bottom", "center", "top"] = "bottom"
    position_x: float | None = Field(default=None, ge=0.0, le=100.0)
    position_y: float | None = Field(default=None, ge=0.0, le=100.0)
    font_size: int = Field(default=48, ge=18, le=120)
    text_color: str = "#FFFFFF"
    highlight_color: str = "#FACC15"
    background_opacity: float = Field(default=0.65, ge=0.0, le=1.0)
    outline: bool = True
    alignment: Literal["left", "center", "right"] = "center"
    enabled: bool = True
    manually_edited: bool = False
    words: list[CaptionWordTiming] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_caption_range(self) -> "CaptionItemSpec":
        if self.end_time <= self.start_time:
            raise ValueError("Caption end_time must be greater than start_time.")
        return self


class SubtitleStyleSpec(BaseModel):
    """Declarative subtitle styling parameters."""

    enabled: bool = False
    style_id: CaptionPresetId = "classic"
    position: Literal["bottom", "center", "top"] = "bottom"
    position_x: float | None = Field(default=None, ge=0.0, le=100.0)
    position_y: float | None = Field(default=None, ge=0.0, le=100.0)
    font_size: int = Field(default=48, ge=18, le=120)
    text_color: str = "#FFFFFF"
    highlight_color: str = "#FACC15"
    caption_script: Literal["auto", "original", "roman"] = "auto"


class AudioTrackSpec(BaseModel):
    """Background music or voiceover track specification and mixing policy."""

    asset_id: str | None = None
    volume: float = Field(default=0.35, ge=0.0, le=1.0)
    original_audio_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    mute_original_audio: bool = False
    preserve_speech: bool = True
    duck_under_speech: bool = True
    fade_in_seconds: float = Field(default=0.5, ge=0.0, le=10.0)
    fade_out_seconds: float = Field(default=1.0, ge=0.0, le=10.0)
    start_offset_seconds: float = Field(default=0.0, ge=0.0)
    loop_to_fit: bool = False


class BeatSyncSettings(BaseModel):
    """Beat synchronization configuration and resolved beat markers for the timeline."""

    enabled: bool = True
    strength: Literal["loose", "balanced", "strict"] = "balanced"
    bpm: float | None = None
    beat_timestamps: list[float] = Field(default_factory=list)
    synced_cut_timestamps: list[float] = Field(default_factory=list)
    confidence: float = 0.0
    is_reliable: bool = False


class EditingRecommendations(BaseModel):
    """High-level creative direction produced alongside the cut list."""

    pacing: str = "balanced"
    visual_progression: str = "chronological"
    storytelling_notes: str = ""
    opening_strategy: str = ""
    ending_strategy: str = ""


class EditingPlanDocument(BaseModel):
    """
    Canonical, renderer-agnostic editing plan shared by Traditional Editor,
    AI Copilot, and FFmpegRenderer.
    """

    schema_version: str = "1.0"
    project_id: str = ""
    user_prompt: str = ""
    editing_style: str = "cinematic"
    plan_summary: str = ""
    storytelling_approach: str = ""
    aspect_ratio: Literal["16:9", "9:16", "1:1", "4:5"] = "9:16"
    width: int = 1080
    height: int = 1920
    target_fps: int = Field(default=30, ge=24, le=60)
    target_duration_seconds: float = 30.0
    estimated_duration_seconds: float = 0.0
    insufficient_footage_notice: str | None = None
    clips: list[TimelineClipSpec] = Field(default_factory=list)
    overlay_clips: list[TimelineClipSpec] = Field(default_factory=list)
    audio_clips: list[TimelineClipSpec] = Field(default_factory=list)
    captions: list[CaptionItemSpec] = Field(default_factory=list)
    sfx_events: list[SfxEventSpec] = Field(default_factory=list)
    recommendations: EditingRecommendations = Field(default_factory=EditingRecommendations)
    subtitles: SubtitleStyleSpec = Field(default_factory=SubtitleStyleSpec)
    background_music: AudioTrackSpec | None = None
    beat_sync: BeatSyncSettings | None = None
    transition_intensity: Literal["minimal", "balanced", "dynamic"] = "balanced"
    revision_number: int = 1
    created_at: str = ""
    generation_status: str = "completed"


class EditingPlanSaveRequest(BaseModel):
    """Manual timeline save payload with optimistic concurrency check."""

    plan: EditingPlanDocument
    base_version: int | None = None
    change_summary: str | None = None


class EditingPlanStatusRead(BaseModel):
    id: str
    project_id: str
    version: int
    status: str
    stage: str
    progress_percent: int
    error_message: str | None = None
    updated_at: datetime


class EditingPlanRead(BaseModel):
    id: str
    project_id: str
    version: int
    prompt: str
    editing_style: str
    aspect_ratio: str
    target_duration_seconds: float
    status: str
    stage: str
    progress_percent: int
    summary: str | None = None
    plan: EditingPlanDocument | None = None
    model_used: str | None = None
    error_message: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
