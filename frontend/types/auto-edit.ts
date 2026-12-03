import type { EditingPlanRead } from "./editing-plan";

export interface EnergyPoint {
  t: number;
  energy: number;
}

export interface MusicalSection {
  start: number;
  end: number;
  label: "quiet" | "moderate" | "high_energy";
  avg_energy: number;
}

export interface MusicAnalysisRead {
  id: string;
  asset_id: string;
  project_id: string;
  audio_fingerprint: string;
  duration: number;
  estimated_bpm: number | null;
  confidence: number;
  is_reliable: boolean;
  beat_timestamps: number[];
  beat_strengths: number[];
  downbeat_candidates: number[];
  onset_timestamps: number[];
  energy_curve: EnergyPoint[];
  waveform_peaks: number[];
  musical_sections: MusicalSection[];
  analysis_version: string;
  error_message: string | null;
  created_at: string;
}

export interface AutoEditAudioSettings {
  background_music_volume: number;
  original_audio_volume: number;
  mute_original_audio: boolean;
  preserve_speech: boolean;
  duck_under_speech: boolean;
  fade_in_seconds: number;
  fade_out_seconds: number;
  start_offset_seconds: number;
  loop_to_fit: boolean;
}

export interface AutoEditRequest {
  prompt: string;
  video_asset_ids: string[];
  soundtrack_asset_id?: string | null;
  target_duration_seconds: number;
  aspect_ratio: "9:16" | "16:9" | "1:1";
  editing_style: string;
  transition_intensity: "minimal" | "balanced" | "dynamic";
  beat_sync_enabled: boolean;
  beat_sync_strength: "loose" | "balanced" | "strict";
  caption_style: "off" | "classic" | "bold" | "karaoke" | "minimal" | "pop";
  caption_script: "auto" | "original" | "roman";
  audio: AutoEditAudioSettings;
  auto_render: boolean;
}

export interface AutoEditResponse {
  plan: EditingPlanRead;
  render_job_id: string | null;
  beat_sync_applied: boolean;
  synced_cut_count: number;
  music_confidence: number | null;
  notices: string[];
}
