export type RenderJobStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled";

export type SubtitlePreset = "classic" | "modern" | "minimal";
export type SubtitlePosition = "bottom" | "center" | "top";
export type CaptionScriptOption = "auto" | "original" | "roman";

export interface SubtitleStyleConfig {
  preset: SubtitlePreset;
  font_size: number;
  position: SubtitlePosition;
  primary_color: string;
  outline_color: string;
  background_color: string;
  include_speaker_labels: boolean;
  caption_script?: CaptionScriptOption;
}

export interface RenderJobCreateInput {
  captions_enabled: boolean;
  subtitle_style?: SubtitleStyleConfig | null;
}

export interface RenderJobRead {
  id: string;
  project_id: string;
  editing_plan_id: string;
  status: RenderJobStatus;
  stage: string;
  progress_percent: number;
  captions_enabled: boolean;
  subtitle_style_json: SubtitleStyleConfig | null;
  output_filename: string | null;
  output_file_size: number | null;
  output_duration: number | null;
  output_width: number | null;
  output_height: number | null;
  model_used: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}
