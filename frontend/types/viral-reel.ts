import type { EditingPlanRead } from "./editing-plan";

export interface ViralReelRequest {
  prompt: string;
  aspect_ratio: "9:16" | "16:9" | "1:1";
  target_duration_seconds: number;
  editing_style: string;
  narrative_template:
    | "auto"
    | "dialogue_first"
    | "music_buildup"
    | "pure_music"
    | "cinematic_story";
  dialogue_asset_id?: string | null;
  soundtrack_asset_id?: string | null;
  manual_drop_sec?: number | null;
  transition_intensity: "subtle" | "balanced" | "dramatic";
  beat_sync_enabled: boolean;
  beat_sync_strength: "loose" | "balanced" | "strict";
  reduced_flashing: boolean;
  caption_style: "off" | "classic" | "bold" | "karaoke" | "minimal" | "pop";
  caption_script: "auto" | "original" | "roman";
  dialogue_volume: number;
  background_music_volume: number;
  original_audio_volume: number;
  mute_original_audio: boolean;
  duck_music_under_dialogue: boolean;
  auto_render: boolean;
}

export interface ViralReelResponse {
  plan: EditingPlanRead;
  render_job_id: string | null;
  narrative_structure: string;
  detected_bpm: number | null;
  drop_timestamp_sec: number | null;
  synced_cut_count: number;
  dialogue_duration_sec: number;
  notices: string[];
}
