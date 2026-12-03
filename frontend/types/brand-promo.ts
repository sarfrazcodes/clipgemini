import type { EditingPlanRead, PromoTypographyPreset } from "./editing-plan";

export interface BrandPromoRequest {
  prompt: string;
  aspect_ratio: "9:16" | "16:9" | "1:1";
  target_duration_seconds: number;
  editing_style: string;
  typography_preset: PromoTypographyPreset;
  animation_intensity: number;
  transition_intensity: "minimal" | "balanced" | "dynamic";
  voiceover_asset_id?: string | null;
  soundtrack_asset_id?: string | null;
  logo_asset_id?: string | null;
  voiceover_volume: number;
  background_music_volume: number;
  duck_music_under_voiceover: boolean;
  mute_original_audio: boolean;
  auto_render: boolean;
}

export interface BrandPromoResponse {
  plan: EditingPlanRead;
  render_job_id: string | null;
  selected_asset_count: number;
  storyboard_scene_count: number;
  notices: string[];
}
