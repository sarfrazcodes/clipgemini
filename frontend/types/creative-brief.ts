export type CreativeMode = "brand_promo" | "viral_reel";

export type AssetRole =
  | "brand_logo"
  | "product_image"
  | "website_screenshot"
  | "feature_screenshot"
  | "screen_recording"
  | "raw_footage"
  | "b_roll"
  | "character_image"
  | "supporting_image"
  | "dialogue"
  | "narration"
  | "soundtrack"
  | "reference_media"
  | "other";

export const ASSET_ROLE_OPTIONS: { value: AssetRole; label: string }[] = [
  { value: "raw_footage", label: "Raw Footage" },
  { value: "b_roll", label: "B-Roll" },
  { value: "character_image", label: "Character Image" },
  { value: "supporting_image", label: "Supporting Image" },
  { value: "brand_logo", label: "Brand Logo" },
  { value: "product_image", label: "Product Image" },
  { value: "website_screenshot", label: "Website Screenshot" },
  { value: "feature_screenshot", label: "Feature Screenshot" },
  { value: "screen_recording", label: "Screen Recording" },
  { value: "soundtrack", label: "Soundtrack" },
  { value: "dialogue", label: "Dialogue" },
  { value: "narration", label: "Narration / Voiceover" },
  { value: "reference_media", label: "Reference Media" },
  { value: "other", label: "Other" },
];

export interface ProjectCreativeBriefRead {
  id: string;
  project_id: string;
  creative_mode: CreativeMode;
  project_purpose: string | null;
  brand_name: string | null;
  product_name: string | null;
  product_description: string | null;
  target_audience: string | null;
  platform: string | null;
  desired_duration: number | null;
  aspect_ratio: string | null;
  editing_style: string | null;
  tone: string | null;
  key_messages: string[];
  product_benefits: string[];
  call_to_action: string | null;
  preferred_language: string | null;
  caption_script: string | null;
  voiceover_configuration: Record<string, unknown> | null;
  soundtrack_asset_id: string | null;
  dialogue_asset_id: string | null;
  transition_intensity: string | null;
  beat_sync_strength: string | null;
  additional_instructions: string | null;
  created_at: string;
  updated_at: string;
}

export type ProjectCreativeBriefUpdate = Partial<
  Omit<ProjectCreativeBriefRead, "id" | "project_id" | "created_at" | "updated_at">
>;

export interface StudioMessageRead {
  id: string;
  conversation_id: string;
  project_id: string;
  role: string;
  content: string;
  message_type: string;
  operation_json: Record<string, unknown>[];
  execution_status: string;
  related_plan_revision: number | null;
  client_request_id: string | null;
  created_at: string;
}

export interface StudioConversationRead {
  id: string;
  project_id: string;
  creative_mode: CreativeMode;
  context_summary: string;
  context_fingerprint: string | null;
  summary_message_count: number;
  created_at: string;
  updated_at: string;
  messages: StudioMessageRead[];
}
