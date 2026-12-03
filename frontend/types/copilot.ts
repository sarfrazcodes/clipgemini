import type { EditingPlanRead } from "@/types/editing-plan";

export interface CopilotOperation {
  op: string;
  clip_id?: string | null;
  asset_id?: string | null;
  caption_id?: string | null;
  [key: string]: unknown;
}

export interface CopilotMessageRead {
  id: string;
  project_id: string;
  role: "user" | "assistant";
  content: string;
  operations: CopilotOperation[];
  resulting_plan_version: number | null;
  status: string;
  error_message: string | null;
  created_at: string;
}

export interface CopilotChatResponse {
  assistant_message: CopilotMessageRead;
  plan: EditingPlanRead | null;
  applied_operations: CopilotOperation[];
}
