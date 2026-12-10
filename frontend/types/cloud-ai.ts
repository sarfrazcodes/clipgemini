export interface StorageHealthRead {
  status: string;
  database_connected: boolean;
  database_dialect: string;
  storage_backend: string;
  max_single_file_mb: number;
  max_total_storage_mb: number;
  used_storage_bytes: number;
  used_storage_mb: number;
  remaining_storage_mb: number;
  usage_percent: number;
  approaching_limit: boolean;
  buckets?: Record<string, string>;
}

export interface StudioAssetRequestRead {
  id: string;
  project_id: string;
  conversation_id: string | null;
  requested_media_type: "image" | "video" | "audio" | string;
  requested_asset_role: string;
  title: string;
  reason: string;
  detailed_description: string;
  recommended_content: string;
  required_or_optional: "required" | "optional" | string;
  status: "pending" | "fulfilled" | "skipped" | string;
  fulfilled_asset_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface CopilotSuggestionItem {
  label: string;
  prompt: string;
  category: string;
  reason?: string;
}

export interface CopilotSuggestionsResponse {
  project_id: string;
  creative_mode: string;
  suggestions: CopilotSuggestionItem[];
}

export interface AutoCreateReelRequest {
  asset_id: string;
  prompt?: string;
  target_duration_seconds?: number;
  aspect_ratio?: "9:16" | "16:9" | "1:1";
  editing_style?: string;
  caption_style?: "off" | "classic" | "bold" | "karaoke" | "minimal" | "pop";
  caption_script?: "auto" | "original" | "roman";
  auto_render?: boolean;
}

export interface AutoCreateReelResponse {
  project_id: string;
  plan_id: string;
  plan_version: number;
  selected_clips_count: number;
  estimated_duration_seconds: number;
  warnings: string[];
  notices: string[];
}

export interface ProductUnderstandingBrief {
  product_name: string;
  tagline: string;
  problem_solved: string;
  target_audience: string;
  key_features: string[];
  tech_stack: string[];
  suggested_promo_scenes: string[];
  suggested_narration_script: string;
}

export interface GitHubRepoAnalysisRead {
  id: string;
  project_id: string;
  repo_url: string;
  owner: string;
  repo_name: string;
  default_branch: string;
  visibility: string;
  last_analyzed_commit_sha: string | null;
  analysis_status: string;
  analysis_json: ProductUnderstandingBrief | Record<string, unknown>;
  error_message: string | null;
  analyzed_at: string | null;
}

export interface TtsVoiceRead {
  voice_id: string;
  name: string;
  category: string;
}

export interface TtsGenerateResponse {
  asset: {
    id: string;
    original_filename: string;
    duration_sec: number | null;
    asset_role: string;
  };
  voice_id: string;
  model_id: string;
  character_count: number;
}

export interface ReferenceStyleProfileRead {
  id: string;
  project_id: string;
  asset_id: string | null;
  content_fingerprint: string;
  status: string;
  profile_json: {
    editing_rhythm?: {
      average_shot_duration_seconds?: number;
      cuts_per_minute?: number;
      opening_hook_duration_seconds?: number;
      buildup_and_payoff_structure?: string;
      ending_structure?: string;
    };
    camera_movement?: {
      dominant_movements?: string[];
      static_shots_ratio?: number;
      speed_ramps_detected?: boolean;
    };
    transition_distribution?: Record<string, number>;
    typography?: {
      font_style?: string;
      caption_placement?: string;
      word_by_word_highlight?: boolean;
      small_labels_usage?: string;
      large_headlines_usage?: string;
    };
    visual_design?: {
      color_palette?: string[];
      contrast?: string;
      aspect_ratio?: string;
    };
    audio_pacing?: {
      estimated_bpm?: number | null;
      beat_driven_cuts?: boolean;
      music_intensity?: string;
    };
    hook_pattern?: string;
    confidence?: number;
    human_readable_summary?: string;
  };
  human_summary: string;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ReferenceReelStatusResponse {
  project_id: string;
  reference_asset: {
    id: string;
    original_filename: string;
    duration_seconds: number | null;
    resolution: string | null;
    width: number | null;
    height: number | null;
    file_size_bytes: number;
  } | null;
  style_profile: ReferenceStyleProfileRead | null;
}

export interface StockProviderStatus {
  provider: string;
  configured: boolean;
  supports_images: boolean;
  supports_videos: boolean;
  attribution_required: boolean;
  note: string;
}

export interface StockQuerySuggestion {
  query: string;
  media_type: "video" | "image";
  orientation: string;
  timeline_purpose: string;
  target_duration_seconds: number;
}

export interface StockCandidateItem {
  provider: string;
  provider_asset_id: string;
  media_type: "video" | "image";
  title: string;
  creator: string;
  source_url: string;
  preview_url: string;
  download_url: string;
  selected_variant: string;
  width: number | null;
  height: number | null;
  orientation: string;
  duration_seconds: number | null;
  estimated_size_bytes: number | null;
  license_name: string;
  license_url: string;
  attribution_requirements: string;
  query_used: string;
}

export interface StockSearchResponse {
  query: string;
  cached: boolean;
  results: StockCandidateItem[];
  providers_used: string[];
  unconfigured_providers: string[];
  provider_warnings: string[];
}

export interface StockMediaRecordRead {
  id: string;
  project_id: string;
  asset_id: string | null;
  provider: string;
  provider_asset_id: string;
  creator: string;
  source_url: string;
  original_media_url: string;
  license_name: string;
  license_url: string;
  attribution_requirements: string;
  selected_variant: string;
  media_type: string;
  query_used: string;
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  downloaded_at: string;
}

export interface StockCreditsManifestResponse {
  project_id: string;
  total_external_assets: number;
  credits: StockMediaRecordRead[];
}

export interface ValidationErrorDetail {
  field_location: string;
  expected_type: string;
  actual_value_type: string;
  message: string;
  model_name: string;
  schema_version: string;
  correlation_id: string;
}

export interface StructuredErrorDetails {
  correlation_id?: string;
  schema_version?: string;
  model_name?: string;
  attempts?: number;
  lifecycle_status?: string;
  recovery_exhausted?: boolean;
  validation_errors?: ValidationErrorDetail[];
}

export interface MotionRecipeDefinition {
  recipe_id: string;
  category: string;
  title: string;
  recommended_for: string;
  default_motion_effect: string;
  default_motion_intensity: number;
  default_transition: string;
  supports_hyperframes_html: boolean;
  sfx_hint: string;
  description: string;
}

export type DirectorLifecycleStatus =
  | "planned"
  | "validated"
  | "executing"
  | "applied"
  | "failed"
  | "rendered"
  | "verified";

export interface CreativeDirectorRequest {
  prompt: string;
  mode?: "guided" | "auto";
  aspect_ratio?: "9:16" | "16:9" | "1:1" | "4:5";
  target_duration_seconds?: number;
  editing_style?: string;
  soundtrack_asset_id?: string | null;
  caption_style?: "off" | "classic" | "bold" | "karaoke" | "minimal" | "pop";
  caption_script?: "auto" | "original" | "roman";
  allow_stock_media?: boolean;
  use_reference_style?: boolean;
  pipeline_mode?: "ffmpeg" | "hyperframes_hybrid";
}

export interface AIAgentProviderStatus {
  provider: string;
  configured: boolean;
  model?: string;
  note?: string;
  allowlisted_tools?: string[];
}
