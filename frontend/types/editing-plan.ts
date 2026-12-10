export type AspectRatioOption = "9:16" | "16:9" | "1:1";
export type CaptionPresetId =
  | "classic"
  | "bold"
  | "karaoke"
  | "minimal"
  | "pop";

export type TransitionType =
  | "cut"
  | "cross_dissolve"
  | "fade_through_black"
  | "wipe_left"
  | "slide_left"
  | "slide_right"
  | "circle_open"
  | "radial"
  | "flash_white"
  | "flash_black"
  | "zoom_transition"
  | "whip_pan"
  | "blur_transition"
  | "glitch";

export interface ClipTransitionSpec {
  type: TransitionType;
  duration_seconds: number;
  transition_alignment: "center" | "start" | "end" | "beat";
  enabled: boolean;
}

export interface AudioTrackSpec {
  asset_id: string | null;
  volume: number;
  original_audio_volume: number;
  mute_original_audio: boolean;
  preserve_speech: boolean;
  duck_under_speech: boolean;
  fade_in_seconds: number;
  fade_out_seconds: number;
  start_offset_seconds: number;
  loop_to_fit: boolean;
}

export interface BeatSyncSettings {
  enabled: boolean;
  strength: "loose" | "balanced" | "strict";
  bpm: number | null;
  beat_timestamps: number[];
  synced_cut_timestamps: number[];
  confidence: number;
  is_reliable: boolean;
}

export interface EditingPlanGenerateInput {
  prompt: string;
  target_duration_seconds: number;
  aspect_ratio: AspectRatioOption;
  editing_style: string;
}

export interface TimelineClipSpec {
  id: string;
  sequence_index: number;
  candidate_id: string;
  asset_id: string;
  original_filename: string;
  item_type: "video" | "image" | "audio";
  track_type: "V1" | "V2" | "A1" | "A2";
  source_start_sec: number;
  source_end_sec: number;
  clip_duration_seconds: number;
  timeline_start_sec: number;
  playback_speed: number;
  selection_reason: string;
  transition_after: "cut";
  transition?: ClipTransitionSpec;
  volume: number;
  muted: boolean;
  enabled: boolean;
  fit_mode: "cover" | "contain" | "blur_bg";
  is_screenshot?: boolean;
  motion?: MotionSpec;
}

export interface OverlayGraphicSpec {
  id: string;
  recipe_id:
    | "floating_ui_card"
    | "dashboard_showcase"
    | "browser_window"
    | "mobile_mockup"
    | "stat_counter"
    | "timeline_diagram"
    | "news_card"
    | "kinetic_headline";
  title: string;
  subtitle?: string;
  metric_value?: string;
  start_time: number;
  end_time: number;
  position: "top" | "center" | "bottom";
  accent_color: string;
  asset_id?: string | null;
  enabled: boolean;
}

export interface CaptionWordTiming {
  text: string;
  start: number;
  end: number;
}

export interface CaptionItemSpec {
  caption_id: string;
  text: string;
  original_text?: string | null;
  romanized_text?: string | null;
  start_time: number;
  end_time: number;
  style_id: CaptionPresetId;
  position: "bottom" | "center" | "top";
  position_x?: number | null;
  position_y?: number | null;
  font_size: number;
  text_color: string;
  highlight_color: string;
  background_opacity: number;
  outline: boolean;
  alignment: "left" | "center" | "right";
  enabled: boolean;
  manually_edited: boolean;
  words?: CaptionWordTiming[];
}

export interface SubtitleStyleSpec {
  enabled: boolean;
  style_id: CaptionPresetId;
  position: "bottom" | "center" | "top";
  position_x?: number | null;
  position_y?: number | null;
  font_size: number;
  text_color: string;
  highlight_color: string;
  caption_script: "auto" | "original" | "roman";
}

export interface EditingRecommendations {
  pacing: string;
  visual_progression: string;
  storytelling_notes: string;
  opening_strategy: string;
  ending_strategy: string;
}

export type MotionEffectType =
  | "static_hold"
  | "zoom_in"
  | "zoom_out"
  | "push_in"
  | "pull_back"
  | "pan_left"
  | "pan_right"
  | "pan_up"
  | "pan_down"
  | "whip_pan"
  | "ken_burns"
  | "zoom_punch"
  | "logo_reveal"
  | "screenshot_feature_zoom";

export type PromoTypographyPreset =
  | "premium_tech"
  | "minimal_modern"
  | "cinematic"
  | "energetic_startup"
  | "clean_corporate";

export interface MotionSpec {
  effect: MotionEffectType;
  intensity: number;
  focus_x: number;
  focus_y: number;
}

export interface LogoOverlaySpec {
  asset_id: string;
  position: "top_left" | "top_right" | "bottom_left" | "bottom_right" | "center";
  scale_ratio: number;
  opacity: number;
  start_time: number;
  end_time?: number | null;
}

export interface VoiceoverTrackSpec {
  asset_id: string | null;
  volume: number;
  start_offset_seconds: number;
  duck_music_under_voiceover: boolean;
}

export interface StoryboardSceneSpec {
  scene_id: string;
  purpose: string;
  duration_seconds: number;
  asset_ids: string[];
  asset_roles: string[];
  visual_composition: string;
  on_screen_text: string;
  voiceover_cue: string;
  motion_effect: MotionEffectType;
  transition: TransitionType;
  cta_strategy: string;
}

export interface AudioEnvelopeSpec {
  enabled: boolean;
  dialogue_end_sec: number;
  music_intro_volume: number;
  buildup_start_sec: number;
  drop_sec: number;
  music_target_volume: number;
}

export interface SfxEventSpec {
  time_sec: number;
  sfx_type: "whoosh" | "bass_drop" | "riser" | "impact" | "pop";
  duration_sec: number;
  volume: number;
  label: string;
}

export interface EditingPlanDocument {
  schema_version: string;
  pipeline_mode?: "ffmpeg" | "hyperframes_hybrid";
  project_id: string;
  user_prompt: string;
  editing_style: string;
  plan_summary: string;
  storytelling_approach: string;
  aspect_ratio: AspectRatioOption;
  width: number;
  height: number;
  target_fps: number;
  target_duration_seconds: number;
  estimated_duration_seconds: number;
  insufficient_footage_notice: string | null;
  clips: TimelineClipSpec[];
  overlay_clips: TimelineClipSpec[];
  overlay_graphics?: OverlayGraphicSpec[];
  audio_clips: TimelineClipSpec[];
  captions: CaptionItemSpec[];
  sfx_events?: SfxEventSpec[];
  subtitles: SubtitleStyleSpec;
  background_music?: AudioTrackSpec | null;
  audio_envelope?: AudioEnvelopeSpec | null;
  voiceover?: VoiceoverTrackSpec | null;
  logo_overlay?: LogoOverlaySpec | null;
  storyboard?: StoryboardSceneSpec[];
  beat_sync?: BeatSyncSettings | null;
  transition_intensity?: "minimal" | "balanced" | "dynamic";
  reduced_flashing?: boolean;
  recommendations: EditingRecommendations;
  revision_number: number;
  created_at: string;
  generation_status: string;
}

export interface EditingPlanRead {
  id: string;
  project_id: string;
  version: number;
  prompt: string;
  editing_style: string;
  aspect_ratio: string;
  target_duration_seconds: number;
  status: "pending" | "processing" | "completed" | "failed";
  stage: string;
  progress_percent: number;
  summary: string | null;
  plan: EditingPlanDocument | null;
  model_used: string | null;
  error_message: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}
