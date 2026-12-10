import type {
  HealthStatus,
  Project,
  ProjectCreateInput,
  ProjectUpdateInput,
} from "@/types/project";
import type { MediaAsset } from "@/types/media";
import type {
  ProjectAnalysisResponse,
  VideoAnalysis,
} from "@/types/analysis";
import type {
  EditingPlanDocument,
  EditingPlanGenerateInput,
  EditingPlanRead,
} from "@/types/editing-plan";
import type {
  CopilotChatResponse,
  CopilotMessageRead,
} from "@/types/copilot";
import type {
  AutoEditRequest,
  AutoEditResponse,
  MusicAnalysisRead,
} from "@/types/auto-edit";
import type { BrandPromoRequest, BrandPromoResponse } from "@/types/brand-promo";
import type { ViralReelRequest, ViralReelResponse } from "@/types/viral-reel";
import type {
  CreativeMode,
  ProjectCreativeBriefRead,
  ProjectCreativeBriefUpdate,
  StudioConversationRead,
} from "@/types/creative-brief";
import type { RenderJobCreateInput, RenderJobRead } from "@/types/render";
import type {
  ProjectTranscriptionsResponse,
  TranscriptionRead,
} from "@/types/transcription";
import type {
  AIAgentProviderStatus,
  AutoCreateReelRequest,
  AutoCreateReelResponse,
  CopilotSuggestionsResponse,
  CreativeDirectorRequest,
  DirectorLifecycleStatus,
  GitHubRepoAnalysisRead,
  MotionRecipeDefinition,
  ReferenceReelStatusResponse,
  StockCandidateItem,
  StockCreditsManifestResponse,
  StockProviderStatus,
  StockQuerySuggestion,
  StockSearchResponse,
  StorageHealthRead,
  StructuredErrorDetails,
  StudioAssetRequestRead,
  TtsGenerateResponse,
  TtsVoiceRead,
} from "@/types/cloud-ai";

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  code?: string;
  details?: StructuredErrorDetails;

  constructor(
    message: string,
    status: number,
    code?: string,
    details?: StructuredErrorDetails
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function extractErrorPayload(response: Response): Promise<{
  message: string;
  code?: string;
  details?: StructuredErrorDetails;
}> {
  try {
    const body = await response.json();
    if (body?.error?.message) {
      return {
        message: String(body.error.message),
        code: body.error.code ? String(body.error.code) : undefined,
        details: body.error.details as StructuredErrorDetails | undefined,
      };
    }
    if (typeof body?.detail === "string") {
      return { message: body.detail };
    }
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
      return { message: String(body.detail[0].msg) };
    }
  } catch {
    // Ignore JSON parse failure and fall back to status text
  }
  return { message: `Request failed with status ${response.status}` };
}

function parseXhrError(xhr: XMLHttpRequest): string {
  try {
    const body = JSON.parse(xhr.responseText);
    if (body?.error?.message) return String(body.error.message);
    if (typeof body?.detail === "string") return body.detail;
  } catch {
    // Ignore parse error
  }
  return `Upload failed with status ${xhr.status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...init?.headers,
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Unable to reach the ClipGemini backend API. Ensure the server is running.",
      0
    );
  }

  if (!response.ok) {
    const errPayload = await extractErrorPayload(response);
    throw new ApiError(
      errPayload.message,
      response.status,
      errPayload.code,
      errPayload.details
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export interface UploadRequestHandle {
  promise: Promise<MediaAsset>;
  abort: () => void;
}

export const apiClient = {
  getHealth: () => request<HealthStatus>("/api/health"),
  listProjects: () => request<Project[]>("/api/v1/projects"),
  getProject: (projectId: string) =>
    request<Project>(`/api/v1/projects/${projectId}`),
  createProject: (payload: ProjectCreateInput) =>
    request<Project>("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateProject: (projectId: string, payload: ProjectUpdateInput) =>
    request<Project>(`/api/v1/projects/${projectId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteProject: (projectId: string) =>
    request<void>(`/api/v1/projects/${projectId}`, {
      method: "DELETE",
    }),

  listProjectAssets: (projectId: string) =>
    request<MediaAsset[]>(`/api/v1/projects/${projectId}/assets`),
  deleteAsset: (assetId: string) =>
    request<void>(`/api/v1/assets/${assetId}`, {
      method: "DELETE",
    }),
  getAssetPreviewUrl: (assetId: string) =>
    `${API_BASE_URL}/api/v1/assets/${assetId}/preview`,
  getAssetThumbnailUrl: (assetId: string) =>
    `${API_BASE_URL}/api/v1/assets/${assetId}/thumbnail`,

  uploadProjectAsset: (
    projectId: string,
    file: File,
    onProgress: (percent: number) => void,
    assetRole?: string
  ): UploadRequestHandle => {
    const xhr = new XMLHttpRequest();

    const promise = new Promise<MediaAsset>((resolve, reject) => {
      const qs = assetRole ? `?asset_role=${encodeURIComponent(assetRole)}` : "";
      xhr.open("POST", `${API_BASE_URL}/api/v1/projects/${projectId}/assets${qs}`);

      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && event.total > 0) {
          const percent = Math.min(
            100,
            Math.round((event.loaded / event.total) * 100)
          );
          onProgress(percent);
        }
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress(100);
          try {
            resolve(JSON.parse(xhr.responseText) as MediaAsset);
          } catch {
            reject(new ApiError("Invalid JSON response from upload endpoint.", xhr.status));
          }
        } else {
          reject(new ApiError(parseXhrError(xhr), xhr.status));
        }
      };

      xhr.onerror = () => {
        reject(
          new ApiError(
            "Network error during upload. Check that the backend API is running.",
            0
          )
        );
      };

      xhr.onabort = () => {
        reject(new ApiError("Upload cancelled.", 0));
      };

      const formData = new FormData();
      formData.append("file", file);
      xhr.send(formData);
    });

    return {
      promise,
      abort: () => xhr.abort(),
    };
  },

  analyzeAsset: (assetId: string) =>
    request<VideoAnalysis>(`/api/v1/assets/${assetId}/analyze`, {
      method: "POST",
    }),
  refreshAssetAnalysis: (assetId: string) =>
    request<VideoAnalysis>(`/api/v1/assets/${assetId}/analyze/refresh`, {
      method: "POST",
    }),
  getAssetAnalysis: (assetId: string) =>
    request<VideoAnalysis>(`/api/v1/assets/${assetId}/analysis`),
  analyzeProject: (projectId: string) =>
    request<ProjectAnalysisResponse>(`/api/v1/projects/${projectId}/analyze`, {
      method: "POST",
    }),
  getProjectAnalysis: (projectId: string) =>
    request<ProjectAnalysisResponse>(`/api/v1/projects/${projectId}/analysis`),

  generateEditingPlan: (
    projectId: string,
    payload: EditingPlanGenerateInput
  ) =>
    request<EditingPlanRead>(
      `/api/v1/projects/${projectId}/editing-plans/generate`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  listEditingPlans: (projectId: string) =>
    request<EditingPlanRead[]>(`/api/v1/projects/${projectId}/editing-plans`),
  getLatestEditingPlan: (projectId: string) =>
    request<EditingPlanRead>(
      `/api/v1/projects/${projectId}/editing-plans/latest`
    ),

  startRenderJob: (planId: string, options?: RenderJobCreateInput) =>
    request<RenderJobRead>(`/api/v1/editing-plans/${planId}/render`, {
      method: "POST",
      body: options ? JSON.stringify(options) : undefined,
    }),
  getRenderJob: (renderJobId: string) =>
    request<RenderJobRead>(`/api/v1/render-jobs/${renderJobId}`),
  listProjectRenderJobs: (projectId: string) =>
    request<RenderJobRead[]>(`/api/v1/projects/${projectId}/render-jobs`),
  cancelRenderJob: (renderJobId: string) =>
    request<RenderJobRead>(`/api/v1/render-jobs/${renderJobId}/cancel`, {
      method: "POST",
    }),
  getRenderPreviewUrl: (renderJobId: string) =>
    `${API_BASE_URL}/api/v1/render-jobs/${renderJobId}/preview`,
  getRenderDownloadUrl: (renderJobId: string) =>
    `${API_BASE_URL}/api/v1/render-jobs/${renderJobId}/download`,

  transcribeAsset: (assetId: string, diarize = false) =>
    request<TranscriptionRead>(`/api/v1/assets/${assetId}/transcribe`, {
      method: "POST",
      body: JSON.stringify({ diarize, tag_audio_events: true }),
    }),
  refreshAssetTranscription: (assetId: string, diarize = false) =>
    request<TranscriptionRead>(`/api/v1/assets/${assetId}/transcribe/refresh`, {
      method: "POST",
      body: JSON.stringify({ diarize, tag_audio_events: true }),
    }),
  transcribeProject: (projectId: string, diarize = false) =>
    request<ProjectTranscriptionsResponse>(
      `/api/v1/projects/${projectId}/transcribe`,
      {
        method: "POST",
        body: JSON.stringify({ diarize, tag_audio_events: true }),
      }
    ),
  getProjectTranscripts: (projectId: string) =>
    request<ProjectTranscriptionsResponse>(
      `/api/v1/projects/${projectId}/transcripts`
    ),
  romanizeTranscript: (assetId: string, force = false) =>
    request<TranscriptionRead>(
      `/api/v1/assets/${assetId}/transcript/romanize?force=${force}`,
      { method: "POST" }
    ),

  saveEditingPlan: (
    projectId: string,
    plan: EditingPlanDocument,
    baseVersion: number | null,
    changeSummary?: string
  ) =>
    request<EditingPlanRead>(
      `/api/v1/projects/${projectId}/editing-plans/current`,
      {
        method: "PUT",
        body: JSON.stringify({
          plan,
          base_version: baseVersion,
          change_summary: changeSummary ?? null,
        }),
      }
    ),
  activateEditingPlan: (planId: string) =>
    request<EditingPlanRead>(`/api/v1/editing-plans/${planId}/activate`, {
      method: "POST",
    }),
  getCopilotHistory: (projectId: string) =>
    request<CopilotMessageRead[]>(
      `/api/v1/projects/${projectId}/copilot/history`
    ),
  sendCopilotMessage: (
    projectId: string,
    message: string,
    clientRequestId?: string
  ) =>
    request<CopilotChatResponse>(`/api/v1/projects/${projectId}/copilot`, {
      method: "POST",
      body: JSON.stringify({
        message,
        client_request_id: clientRequestId ?? null,
      }),
    }),
  analyzeMusic: (assetId: string, force = false) =>
    request<MusicAnalysisRead>(
      `/api/v1/assets/${assetId}/music-analysis?force=${force ? "true" : "false"}`,
      { method: "POST" }
    ),
  getMusicAnalysis: (assetId: string) =>
    request<MusicAnalysisRead>(`/api/v1/assets/${assetId}/music-analysis`),
  runAutoEdit: (projectId: string, payload: AutoEditRequest) =>
    request<AutoEditResponse>(`/api/v1/projects/${projectId}/auto-edit`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runBrandPromo: (projectId: string, payload: BrandPromoRequest) =>
    request<BrandPromoResponse>(`/api/v1/projects/${projectId}/brand-promo`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runViralReel: (projectId: string, payload: ViralReelRequest) =>
    request<ViralReelResponse>(`/api/v1/projects/${projectId}/viral-reel`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getCreativeBrief: (projectId: string) =>
    request<ProjectCreativeBriefRead>(
      `/api/v1/projects/${projectId}/creative-brief`
    ),
  updateCreativeBrief: (
    projectId: string,
    payload: ProjectCreativeBriefUpdate
  ) =>
    request<ProjectCreativeBriefRead>(
      `/api/v1/projects/${projectId}/creative-brief`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),
  updateCreativeMode: (projectId: string, creativeMode: CreativeMode) =>
    request<ProjectCreativeBriefRead>(
      `/api/v1/projects/${projectId}/creative-mode`,
      {
        method: "PATCH",
        body: JSON.stringify({ creative_mode: creativeMode }),
      }
    ),
  getStudioConversation: (projectId: string) =>
    request<StudioConversationRead>(
      `/api/v1/projects/${projectId}/studio-conversation`
    ),
  updateAssetRole: (assetId: string, assetRole: string) =>
    request<MediaAsset>(`/api/v1/assets/${assetId}/role`, {
      method: "PATCH",
      body: JSON.stringify({ asset_role: assetRole }),
    }),
  getStorageHealth: () => request<StorageHealthRead>("/api/health/storage"),
  listAssetRequests: (projectId: string, status?: string) =>
    request<StudioAssetRequestRead[]>(
      `/api/v1/projects/${projectId}/asset-requests${
        status ? `?status=${encodeURIComponent(status)}` : ""
      }`
    ),
  fulfillAssetRequest: (requestId: string, assetIds: string[]) =>
    request<StudioAssetRequestRead>(
      `/api/v1/asset-requests/${requestId}/fulfill`,
      {
        method: "POST",
        body: JSON.stringify({ asset_ids: assetIds }),
      }
    ),
  skipAssetRequest: (requestId: string) =>
    request<StudioAssetRequestRead>(
      `/api/v1/asset-requests/${requestId}/skip`,
      { method: "POST" }
    ),
  getCopilotSuggestions: (projectId: string) =>
    request<CopilotSuggestionsResponse>(
      `/api/v1/projects/${projectId}/copilot/suggestions`
    ),
  autoCreateReel: (projectId: string, payload: AutoCreateReelRequest) =>
    request<AutoCreateReelResponse>(
      `/api/v1/projects/${projectId}/auto-create-reel`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  analyzeGithubRepo: (projectId: string, repoUrl: string, force = false) =>
    request<GitHubRepoAnalysisRead>(
      `/api/v1/projects/${projectId}/github-repo`,
      {
        method: "POST",
        body: JSON.stringify({ repo_url: repoUrl, force }),
      }
    ),
  getGithubRepo: (projectId: string) =>
    request<GitHubRepoAnalysisRead>(
      `/api/v1/projects/${projectId}/github-repo`
    ),
  listTtsVoices: () => request<TtsVoiceRead[]>("/api/v1/tts/voices"),
  generateTts: (
    projectId: string,
    payload: {
      text: string;
      voice_id?: string;
      model_id?: string;
      filename_prefix?: string;
    }
  ) =>
    request<TtsGenerateResponse>(`/api/v1/projects/${projectId}/tts`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  reorderProjectAssets: (projectId: string, assetIds: string[]) =>
    request<MediaAsset[]>(`/api/v1/projects/${projectId}/assets/reorder`, {
      method: "POST",
      body: JSON.stringify({ asset_ids: assetIds }),
    }),
  getReferenceReel: (projectId: string) =>
    request<ReferenceReelStatusResponse>(
      `/api/v1/projects/${projectId}/reference-reel`
    ),
  uploadReferenceReel: (
    projectId: string,
    file: File,
    onProgress: (percent: number) => void
  ): { promise: Promise<ReferenceReelStatusResponse>; abort: () => void } => {
    const xhr = new XMLHttpRequest();
    const promise = new Promise<ReferenceReelStatusResponse>((resolve, reject) => {
      xhr.open(
        "POST",
        `${API_BASE_URL}/api/v1/projects/${projectId}/reference-reel`
      );
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total > 0) {
          onProgress(Math.min(100, Math.round((e.loaded / e.total) * 100)));
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress(100);
          try {
            resolve(JSON.parse(xhr.responseText) as ReferenceReelStatusResponse);
          } catch {
            reject(new ApiError("Invalid JSON response from reference upload.", xhr.status));
          }
        } else {
          reject(new ApiError("Reference upload failed.", xhr.status));
        }
      };
      xhr.onerror = () => reject(new ApiError("Network error during reference upload.", 0));
      xhr.onabort = () => reject(new ApiError("Reference upload cancelled.", 0));
      const formData = new FormData();
      formData.append("file", file);
      xhr.send(formData);
    });
    return { promise, abort: () => xhr.abort() };
  },
  analyzeReferenceReel: (projectId: string, force = false) =>
    request<ReferenceReelStatusResponse>(
      `/api/v1/projects/${projectId}/reference-reel/analyze?force=${force ? "true" : "false"}`,
      { method: "POST" }
    ),
  deleteReferenceReel: (projectId: string) =>
    request<void>(`/api/v1/projects/${projectId}/reference-reel`, {
      method: "DELETE",
    }),
  listStockProviders: () => request<StockProviderStatus[]>("/api/v1/stock/providers"),
  suggestStockQueries: (projectId: string, prompt = "") =>
    request<StockQuerySuggestion[]>(
      `/api/v1/projects/${projectId}/stock/suggest-queries`,
      {
        method: "POST",
        body: JSON.stringify({ prompt, max_queries: 6 }),
      }
    ),
  searchStockMedia: (
    projectId: string,
    payload: {
      query: string;
      media_type?: "all" | "video" | "image";
      orientation?: "all" | "portrait" | "landscape" | "square";
      providers?: string[] | null;
      limit?: number;
    }
  ) =>
    request<StockSearchResponse>(`/api/v1/projects/${projectId}/stock/search`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  selectStockMedia: (
    projectId: string,
    candidate: StockCandidateItem,
    assetRole = "stock_media"
  ) =>
    request<{ asset: MediaAsset; provenance: Record<string, unknown> }>(
      `/api/v1/projects/${projectId}/stock/select`,
      {
        method: "POST",
        body: JSON.stringify({ candidate, asset_role: assetRole }),
      }
    ),
  getStockCredits: (projectId: string) =>
    request<StockCreditsManifestResponse>(
      `/api/v1/projects/${projectId}/stock/credits`
    ),
  runCreativeDirector: (projectId: string, payload: CreativeDirectorRequest) =>
    request<{
      project_id: string;
      correlation_id: string;
      schema_version: string;
      lifecycle_status: DirectorLifecycleStatus;
      plan: EditingPlanRead;
      mode: string;
      reference_inspired: boolean;
      captions_generated_count: number;
      missing_transcript_asset_ids: string[];
      suggested_stock_queries: StockQuerySuggestion[];
      stock_assets_added: string[];
      warnings: string[];
    }>(`/api/v1/projects/${projectId}/creative-director/plan`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listMotionRecipes: () =>
    request<MotionRecipeDefinition[]>("/api/v1/ai/motion-recipes"),
  listAiProviders: () => request<AIAgentProviderStatus[]>("/api/v1/ai/providers"),
};
