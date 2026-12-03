export interface AnalysisScene {
  scene_index: number;
  start_time: number;
  end_time: number;
  representative_frame_timestamp: number;
  description: string;
  visible_elements: string[];
  activities: string[];
  shot_type: string;
}

export interface InterestingMoment {
  start_time: number;
  end_time: number;
  representative_timestamp?: number | null;
  description: string;
  visual_importance_score: number;
  reason: string;
}

export type AnalysisJobStatus = "pending" | "processing" | "completed" | "failed";

export interface VideoAnalysis {
  id: string;
  asset_id: string;
  status: AnalysisJobStatus;
  stage: string;
  progress_percent: number;
  summary: string | null;
  environment: string | null;
  visual_style: string | null;
  activities: string[];
  objects: string[];
  people_present: boolean | null;
  camera_observations: string | null;
  mood: string | null;
  scenes: AnalysisScene[];
  interesting_moments: InterestingMoment[];
  model_used: string | null;
  error_message: string | null;
  analyzed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectAnalysisResponse {
  project_id: string;
  total_assets: number;
  analyses: VideoAnalysis[];
}
