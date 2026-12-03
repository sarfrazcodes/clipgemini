export interface TranscriptWord {
  text: string;
  type: "word" | "spacing" | "audio_event";
  start: number | null;
  end: number | null;
  speaker_id: string | null;
  channel_index: number | null;
  logprob: number | null;
}

export type TranscriptionStatus =
  | "pending"
  | "processing"
  | "completed"
  | "no_audio"
  | "no_speech_detected"
  | "failed";

export interface TranscriptionRead {
  id: string;
  asset_id: string;
  status: TranscriptionStatus;
  stage: string;
  progress_percent: number;
  full_text: string | null;
  detected_language: string | null;
  language_probability: number | null;
  diarize: boolean;
  tag_audio_events: boolean;
  words: TranscriptWord[];
  speakers: string[];
  audio_events: TranscriptWord[];
  model_id: string | null;
  romanized_text: string | null;
  romanized_words: TranscriptWord[];
  romanization_status: string;
  romanization_model: string | null;
  romanization_error: string | null;
  default_caption_script: "original" | "roman";
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectTranscriptionsResponse {
  project_id: string;
  total_assets: number;
  transcriptions: TranscriptionRead[];
}
