"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertCircle, ArrowLeft, Clapperboard } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { VideoUploader } from "@/components/upload/video-uploader";
import { MediaLibraryGrid } from "@/components/upload/media-library-grid";
import { VideoPreviewModal } from "@/components/preview/video-preview-modal";
import { AiAnalysisPanel } from "@/components/analysis/ai-analysis-panel";
import { AiEditingPanel } from "@/components/editor/ai-editing-panel";
import { AudioCaptionsPanel } from "@/components/editor/audio-captions-panel";
import { apiClient } from "@/services/api";
import type { MediaAsset } from "@/types/media";
import type { Project } from "@/types/project";
import type { VideoAnalysis } from "@/types/analysis";
import type {
  EditingPlanGenerateInput,
  EditingPlanRead,
} from "@/types/editing-plan";
import type { RenderJobCreateInput, RenderJobRead } from "@/types/render";
import type { TranscriptionRead } from "@/types/transcription";

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const projectId = params?.id;
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [project, setProject] = useState<Project | null>(null);
  const [assets, setAssets] = useState<MediaAsset[]>([]);
  const [analysesByAssetId, setAnalysesByAssetId] = useState<
    Record<string, VideoAnalysis>
  >({});
  const [transcriptsByAssetId, setTranscriptsByAssetId] = useState<
    Record<string, TranscriptionRead>
  >({});
  const [plans, setPlans] = useState<EditingPlanRead[]>([]);
  const [renderJobs, setRenderJobs] = useState<RenderJobRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [previewState, setPreviewState] = useState<{
    asset: MediaAsset;
    initialTimeSec: number;
  } | null>(null);

  const applyProjectAnalysis = useCallback((analyses: VideoAnalysis[]) => {
    const map: Record<string, VideoAnalysis> = {};
    for (const item of analyses) {
      map[item.asset_id] = item;
    }
    setAnalysesByAssetId(map);
  }, []);

  const applyProjectTranscripts = useCallback((items: TranscriptionRead[]) => {
    const map: Record<string, TranscriptionRead> = {};
    for (const item of items) {
      map[item.asset_id] = item;
    }
    setTranscriptsByAssetId(map);
  }, []);

  const refreshAssets = useCallback(async () => {
    if (!projectId) return;
    try {
      const [updatedAssets, analysisRes] = await Promise.all([
        apiClient.listProjectAssets(projectId),
        apiClient.getProjectAnalysis(projectId),
      ]);
      setAssets(updatedAssets);
      applyProjectAnalysis(analysisRes.analyses);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to refresh media library."
      );
    }
  }, [projectId, applyProjectAnalysis]);

  useEffect(() => {
    if (!projectId) return;
    let active = true;

    async function loadWorkspace() {
      try {
        const [proj, media, analysisRes, transcriptRes, planList, jobList] =
          await Promise.all([
            apiClient.getProject(projectId),
            apiClient.listProjectAssets(projectId),
            apiClient.getProjectAnalysis(projectId),
            apiClient.getProjectTranscripts(projectId),
            apiClient.listEditingPlans(projectId),
            apiClient.listProjectRenderJobs(projectId),
          ]);
        if (active) {
          setProject(proj);
          setAssets(media);
          applyProjectAnalysis(analysisRes.analyses);
          applyProjectTranscripts(transcriptRes.transcriptions);
          setPlans(planList);
          setRenderJobs(jobList);
          setError(null);
        }
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error ? err.message : "Failed to load project."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    loadWorkspace();
    return () => {
      active = false;
    };
  }, [projectId, applyProjectAnalysis, applyProjectTranscripts]);

  const hasActiveAnalysis = useMemo(
    () =>
      Object.values(analysesByAssetId).some(
        (a) => a.status === "pending" || a.status === "processing"
      ),
    [analysesByAssetId]
  );

  const hasActivePlan = useMemo(
    () =>
      plans.some((p) => p.status === "pending" || p.status === "processing"),
    [plans]
  );

  const hasActiveRender = useMemo(
    () =>
      renderJobs.some(
        (j) => j.status === "pending" || j.status === "processing"
      ),
    [renderJobs]
  );

  const hasActiveTranscription = useMemo(
    () =>
      Object.values(transcriptsByAssetId).some(
        (t) => t.status === "pending" || t.status === "processing"
      ),
    [transcriptsByAssetId]
  );

  useEffect(() => {
    if (
      !projectId ||
      (!hasActiveAnalysis &&
        !hasActivePlan &&
        !hasActiveRender &&
        !hasActiveTranscription)
    )
      return;
    const interval = window.setInterval(async () => {
      try {
        if (hasActiveAnalysis) {
          const res = await apiClient.getProjectAnalysis(projectId);
          applyProjectAnalysis(res.analyses);
        }
        if (hasActiveTranscription) {
          const res = await apiClient.getProjectTranscripts(projectId);
          applyProjectTranscripts(res.transcriptions);
        }
        if (hasActivePlan) {
          const updatedPlans = await apiClient.listEditingPlans(projectId);
          setPlans(updatedPlans);
        }
        if (hasActiveRender) {
          const updatedJobs = await apiClient.listProjectRenderJobs(projectId);
          setRenderJobs(updatedJobs);
        }
      } catch {
        // Keep polling silently on transient errors
      }
    }, 2000);
    return () => window.clearInterval(interval);
  }, [
    projectId,
    hasActiveAnalysis,
    hasActiveTranscription,
    hasActivePlan,
    hasActiveRender,
    applyProjectAnalysis,
    applyProjectTranscripts,
  ]);

  async function handleDeleteAsset(assetId: string) {
    try {
      await apiClient.deleteAsset(assetId);
      setAssets((prev) => prev.filter((item) => item.id !== assetId));
      setAnalysesByAssetId((prev) => {
        const next = { ...prev };
        delete next[assetId];
        return next;
      });
      if (previewState?.asset.id === assetId) {
        setPreviewState(null);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to delete media asset."
      );
    }
  }

  async function handleAnalyzeAsset(assetId: string, refresh = false) {
    const record = refresh
      ? await apiClient.refreshAssetAnalysis(assetId)
      : await apiClient.analyzeAsset(assetId);
    setAnalysesByAssetId((prev) => ({ ...prev, [assetId]: record }));
  }

  async function handleAnalyzeAll() {
    if (!projectId) return;
    const res = await apiClient.analyzeProject(projectId);
    applyProjectAnalysis(res.analyses);
  }

  async function handleGeneratePlan(input: EditingPlanGenerateInput) {
    if (!projectId) return;
    const created = await apiClient.generateEditingPlan(projectId, input);
    setPlans((prev) => [created, ...prev]);
  }

  async function handleStartRender(
    planId: string,
    options?: RenderJobCreateInput
  ) {
    const created = await apiClient.startRenderJob(planId, options);
    setRenderJobs((prev) => [created, ...prev]);
  }

  async function handleTranscribeAsset(
    assetId: string,
    refresh = false,
    diarize = false
  ) {
    const rec = refresh
      ? await apiClient.refreshAssetTranscription(assetId, diarize)
      : await apiClient.transcribeAsset(assetId, diarize);
    setTranscriptsByAssetId((prev) => ({ ...prev, [assetId]: rec }));
  }

  async function handleTranscribeAll(diarize = false) {
    if (!projectId) return;
    const res = await apiClient.transcribeProject(projectId, diarize);
    applyProjectTranscripts(res.transcriptions);
  }

  async function handleRomanizeAsset(assetId: string, force = false) {
    const rec = await apiClient.romanizeTranscript(assetId, force);
    setTranscriptsByAssetId((prev) => ({ ...prev, [assetId]: rec }));
  }

  async function handleCancelRender(renderJobId: string) {
    const updated = await apiClient.cancelRenderJob(renderJobId);
    setRenderJobs((prev) =>
      prev.map((j) => (j.id === renderJobId ? updated : j))
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#09090b] text-zinc-100">
      <header className="flex h-14 items-center justify-between border-b border-zinc-800 bg-[#111114] px-6">
        <div className="flex items-center gap-3">
          <Link href="/dashboard">
            <Button variant="ghost" size="sm">
              <ArrowLeft className="h-4 w-4" />
              Dashboard
            </Button>
          </Link>
          <span className="text-zinc-700">/</span>
          <div className="flex items-center gap-2">
            <Clapperboard className="h-4 w-4 text-blue-500" />
            <span className="text-sm font-medium text-zinc-100">
              {project ? project.name : "ClipGemini"}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {project && <Badge>{project.status}</Badge>}
          {projectId && (
            <Link href={`/projects/${projectId}/studio`}>
              <Button size="sm">Open Studio</Button>
            </Link>
          )}
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">
        {loading && (
          <div className="rounded-lg border border-zinc-800 bg-[#111114] p-8 text-sm text-zinc-400">
            Loading project workspace...
          </div>
        )}

        {error && (
          <div className="mb-6 flex items-center justify-between rounded-lg border border-red-900/60 bg-red-950/40 p-4 text-sm text-red-200">
            <div className="flex items-center gap-2.5">
              <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
              <span>{error}</span>
            </div>
            {!project && (
              <Link href="/dashboard">
                <Button variant="outline" size="sm">
                  Back to Dashboard
                </Button>
              </Link>
            )}
          </div>
        )}

        {project && !loading && (
          <div className="space-y-8">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-zinc-800/80 pb-5">
              <div>
                <h1 className="text-xl font-semibold text-zinc-100">
                  {project.name}
                </h1>
                {project.description && (
                  <p className="mt-1 text-sm text-zinc-400">
                    {project.description}
                  </p>
                )}
              </div>
              <div className="text-xs text-zinc-500">
                {assets.length} / 5 clips uploaded
              </div>
            </div>

            <VideoUploader
              projectId={project.id}
              onUploadComplete={refreshAssets}
              fileInputRef={fileInputRef}
            />

            <section className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-semibold text-zinc-100">
                  Media Library
                </h2>
                <span className="text-xs text-zinc-500">
                  {assets.length} {assets.length === 1 ? "clip" : "clips"}
                </span>
              </div>

              <MediaLibraryGrid
                assets={assets}
                onPreview={(asset) =>
                  setPreviewState({ asset, initialTimeSec: 0 })
                }
                onDelete={handleDeleteAsset}
                onBrowseClick={() => fileInputRef.current?.click()}
              />
            </section>

            <AiAnalysisPanel
              assets={assets}
              analysesByAssetId={analysesByAssetId}
              onAnalyzeAsset={handleAnalyzeAsset}
              onAnalyzeAll={handleAnalyzeAll}
              onSeekScene={(asset, startTimeSec) =>
                setPreviewState({ asset, initialTimeSec: startTimeSec })
              }
            />

            <AudioCaptionsPanel
              assets={assets}
              transcriptsByAssetId={transcriptsByAssetId}
              onTranscribeAsset={handleTranscribeAsset}
              onTranscribeAll={handleTranscribeAll}
              onRomanizeAsset={handleRomanizeAsset}
            />

            <AiEditingPanel
              assets={assets}
              analysesByAssetId={analysesByAssetId}
              transcriptsByAssetId={transcriptsByAssetId}
              plans={plans}
              renderJobs={renderJobs}
              onGeneratePlan={handleGeneratePlan}
              onAnalyzeAll={handleAnalyzeAll}
              onTranscribeAll={() => handleTranscribeAll(false)}
              onSeekClip={(asset, startTimeSec) =>
                setPreviewState({ asset, initialTimeSec: startTimeSec })
              }
              onStartRender={handleStartRender}
              onCancelRender={handleCancelRender}
            />
          </div>
        )}
      </main>

      <VideoPreviewModal
        asset={previewState?.asset ?? null}
        initialTimeSec={previewState?.initialTimeSec ?? 0}
        onClose={() => setPreviewState(null)}
      />
    </div>
  );
}
