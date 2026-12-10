export interface MediaAsset {
  id: string;
  project_id: string;
  original_filename: string;
  content_type: string;
  media_type?: "video" | "image" | "audio";
  file_size_bytes: number;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  resolution: string | null;
  orientation?: "portrait" | "landscape" | "square" | null;
  has_audio?: boolean;
  frame_rate: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  container_format: string | null;
  upload_status: string;
  asset_role?: string;
  has_thumbnail: boolean;
  created_at: string;
}

export type UploadItemStatus =
  | "queued"
  | "uploading"
  | "completed"
  | "failed"
  | "cancelled";

export interface UploadTaskItem {
  id: string;
  file: File;
  filename: string;
  sizeBytes: number;
  progress: number;
  status: UploadItemStatus;
  error?: string;
}
