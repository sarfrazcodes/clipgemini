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
    "flash_white",
    "flash_black",
    "zoom_transition",
    "whip_pan",
    "blur_transition",
    "glitch",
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
    "flash_white",
    "flash_black",
    "zoom_transition",
    "whip_pan",
    "blur_transition",
    "glitch",
)
SfxType = Literal["whoosh", "bass_drop", "riser", "impact", "pop"]
MotionEffectType = Literal[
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
]
ALLOWED_MOTION_EFFECTS: tuple[str, ...] = (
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
)
PromoTypographyPreset = Literal[
    "premium_tech",
    "minimal_modern",
    "cinematic",
    "energetic_startup",
    "clean_corporate",
]


class MotionKeyframeSpec(BaseModel):
    """Keyframe controlling deterministic zoom and camera target over time."""

    time_offset_sec: float = Field(default=0.0, ge=0.0)
    zoom: float = Field(default=1.0, ge=1.0, le=2.0)
    focus_x: float = Field(default=0.5, ge=0.1, le=0.9)
    focus_y: float = Field(default=0.5, ge=0.1, le=0.9)


class MotionSpec(BaseModel):
    """Validated motion graphics parameters executed deterministically by FFmpeg."""

    effect: MotionEffectType = "static_hold"
    intensity: float = Field(default=0.35, ge=0.0, le=1.0)
    focus_x: float = Field(default=0.5, ge=0.1, le=0.9)
    focus_y: float = Field(default=0.5, ge=0.1, le=0.9)
    keyframes: list[MotionKeyframeSpec] = Field(default_factory=list)


class LogoOverlaySpec(BaseModel):
    """Persistent brand logo overlay configuration."""

    asset_id: str
    position: Literal["top_left", "top_right", "bottom_left", "bottom_right", "center"] = "top_right"
    scale_ratio: float = Field(default=0.14, ge=0.05, le=0.45)
    opacity: float = Field(default=0.9, ge=0.1, le=1.0)
    start_time: float = Field(default=0.0, ge=0.0)
    end_time: float | None = Field(default=None, ge=0.0)


class VoiceoverTrackSpec(BaseModel):
    """Uploaded narration / voiceover track configuration."""

    asset_id: str | None = None
    volume: float = Field(default=1.0, ge=0.0, le=2.0)
    start_offset_seconds: float = Field(default=0.0, ge=0.0)
    duck_music_under_voiceover: bool = True


class AudioEnvelopeSpec(BaseModel):
    """Dynamic soundtrack volume automation for dialogue-first & beat-drop edits."""

    enabled: bool = False
    dialogue_end_sec: float = Field(default=0.0, ge=0.0)
    music_intro_volume: float = Field(default=0.08, ge=0.0, le=1.0)
    buildup_start_sec: float = Field(default=0.0, ge=0.0)
    drop_sec: float = Field(default=0.0, ge=0.0)
    music_target_volume: float = Field(default=0.65, ge=0.0, le=1.0)


class StoryboardSceneSpec(BaseModel):
    """Editable Brand Promo storyboard scene mapped onto the shared timeline."""

    scene_id: str
    purpose: str
    duration_seconds: float = Field(gt=0.1)
    asset_ids: list[str] = Field(default_factory=list)
    asset_roles: list[str] = Field(default_factory=list)
    visual_composition: str = ""
    on_screen_text: str = ""
    voiceover_cue: str = ""
    motion_effect: MotionEffectType = "zoom_in"
    transition: TransitionType = "cut"
    cta_strategy: str = ""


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
    fit_mode: Literal["cover", "contain", "blur_bg"] = "cover"
    is_screenshot: bool = False
    motion: MotionSpec = Field(default_factory=MotionSpec)

    @model_validator(mode="after")
    def validate_clip_bounds(self) -> "TimelineClipSpec":
        if self.source_end_sec <= self.source_start_sec:
            raise ValueError("source_end_sec must be greater than source_start_sec.")
        if self.clip_duration_seconds <= 0:
            self.clip_duration_seconds = round(
                (self.source_end_sec - self.source_start_sec) / self.playback_speed, 3
            )
        return self


class OverlayGraphicSpec(BaseModel):
    """Animated UI card / HUD / data callout synchronized to canonical timeline."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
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
    end_time: float = Field(ge=0.1)
    position: Literal["top", "center", "bottom"] = "top"
    accent_color: str = "#3B82F6"
    asset_id: str | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_graphic_bounds(self) -> "OverlayGraphicSpec":
        if self.end_time <= self.start_time:
            raise ValueError("Overlay graphic end_time must exceed start_time.")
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
    text_role: Literal[
        "caption",
        "headline",
        "supporting",
        "label",
        "feature_title",
        "benefit_callout",
        "brand_name",
        "cta",
        "website_url",
    ] = "caption"
    font_family: str = "DejaVu Sans"
    font_weight: Literal["normal", "bold", "extrabold"] = "bold"
    background_color: str | None = None
    entry_animation: Literal["none", "fade", "pop", "slide_up"] = "none"
    exit_animation: Literal["none", "fade"] = "none"
    animation_duration_sec: float = Field(default=0.18, ge=0.0, le=1.0)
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
    typography_preset: PromoTypographyPreset | None = None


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

    schema_version: str = "2.0"
    pipeline_mode: Literal["ffmpeg", "hyperframes_hybrid"] = "ffmpeg"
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
    overlay_graphics: list[OverlayGraphicSpec] = Field(default_factory=list)
    audio_clips: list[TimelineClipSpec] = Field(default_factory=list)
    captions: list[CaptionItemSpec] = Field(default_factory=list)
    sfx_events: list[SfxEventSpec] = Field(default_factory=list)
    recommendations: EditingRecommendations = Field(default_factory=EditingRecommendations)
    subtitles: SubtitleStyleSpec = Field(default_factory=SubtitleStyleSpec)
    background_music: AudioTrackSpec | None = None
    audio_envelope: AudioEnvelopeSpec | None = None
    voiceover: VoiceoverTrackSpec | None = None
    logo_overlay: LogoOverlaySpec | None = None
    storyboard: list[StoryboardSceneSpec] = Field(default_factory=list)
    beat_sync: BeatSyncSettings | None = None
    transition_intensity: Literal["minimal", "balanced", "dynamic"] = "balanced"
    reduced_flashing: bool = False
    reference_inspired: bool = False
    reference_profile_id: str | None = None
    creative_rationale: str = ""
    credits_manifest: list[dict[str, str]] = Field(default_factory=list)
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
