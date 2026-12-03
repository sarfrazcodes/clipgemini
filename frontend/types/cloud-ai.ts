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
  user_instruction?: string;
  soundtrack_asset_id?: string | null;
  target_duration_sec?: number | null;
  include_captions?: boolean;
  caption_style?: string;
  max_frames?: number;
}

export interface AutoCreateReelResponse {
  project_id: string;
  plan_id: string;
  plan_version: number;
  status: string;
  frames_sampled: number;
  clips_selected: number;
  beats_detected: number;
  duration_sec: number;
  soundtrack_request_created?: StudioAssetRequestRead | null;
  summary: string;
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
