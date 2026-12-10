"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { X } from "lucide-react";
import { StudioToolbar } from "@/components/studio/studio-toolbar";
import { MediaLibraryPanel } from "@/components/studio/media-library-panel";
import { TimelinePanel } from "@/components/studio/timeline-panel";
import { VideoPreviewPanel } from "@/components/studio/video-preview-panel";
import { CaptionEditorPanel } from "@/components/studio/caption-editor-panel";
import { CreativeDirectorSidebar } from "@/components/studio/creative-director-sidebar";
import { BrandPromoModal } from "@/components/studio/brand-promo-modal";
import { CreativeBriefModal } from "@/components/studio/creative-brief-modal";
import { ViralReelModal } from "@/components/studio/viral-reel-modal";
import { RenderPanel } from "@/components/editor/render-panel";
import { VideoPreviewModal } from "@/components/preview/video-preview-modal";
import { apiClient } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type { VideoAnalysis } from "@/types/analysis";
import type { MusicAnalysisRead } from "@/types/auto-edit";
import type { ProjectCreativeBriefRead } from "@/types/creative-brief";
import type { CopilotMessageRead } from "@/types/copilot";
import type { EditingPlanRead } from "@/types/editing-plan";
import type { MediaAsset } from "@/types/media";
import type { Project } from "@/types/project";
import type { RenderJobCreateInput, RenderJobRead } from "@/types/render";
import type { TranscriptionRead } from "@/types/transcription";

export default function ProjectStudioPage() {
  const params = useParams<{ id: string }>();
  const projectId = params?.id;

  const [project, setProject] = useState<Project | null>(null);
  const [assets, setAssets] = useState<MediaAsset[]>([]);
  const [analysesByAssetId, setAnalysesByAssetId] = useState<
    Record<string, VideoAnalysis>
  >({});
  const [transcriptsByAssetId, setTranscriptsByAssetId] = useState<
    Record<string, TranscriptionRead>
  >({});
  const [copilotMessages, setCopilotMessages] = useState<CopilotMessageRead[]>(
    []
  );
  const [renderJobs, setRenderJobs] = useState<RenderJobRead[]>([]);
  const [latestPlanRead, setLatestPlanRead] = useState<EditingPlanRead | null>(
    null
  );

  const [loading, setLoading] = useState(true);
  const [showCaptionsEditor, setShowCaptionsEditor] = useState(false);
  const [showAutoEditModal, setShowAutoEditModal] = useState(false);
  const [showBriefModal, setShowBriefModal] = useState(false);
  const [showExportModal, setShowExportModal] = useState(false);
  const [creativeBrief, setCreativeBrief] =
    useState<ProjectCreativeBriefRead | null>(null);
  const [musicAnalysis] = useState<MusicAnalysisRead | null>(null);
  const [previewAsset, setPreviewAsset] = useState<MediaAsset | null>(null);
  const [guideDismissed, setGuideDismissed] = useState(false);

  // Resizable 3-panel + timeline sizes in pixels
  const [leftWidth, setLeftWidth] = useState(260);
  const [rightWidth, setRightWidth] = useState(340);
  const [timelineHeight, setTimelineHeight] = useState(296);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);

  const {
    initFromPlan,
    applyRemotePlan,
    dirty,
    commitSave,
    selectedItem,
    setSelectedItem,
    playheadSec,
    setPlayheadSec,
    isPlaying,
    setIsPlaying,
    undo,
    redo,
    deleteClip,
    deleteCaption,
    splitClipAtPlayhead,
    copySelectedClip,
    pasteClipboardClip,
    planDoc,
    activePlanId,
    activeVersion,
  } = useStudioStore();

  const assetsById = useMemo(() => {
    const map: Record<string, MediaAsset> = {};
    for (const a of assets) map[a.id] = a;
    return map;
  }, [assets]);

  const loadWorkspace = useCallback(async () => {
    if (!projectId) return;
    try {
      const [proj, media, analysisRes, transcriptRes, plans, jobs, chatHist, brief] =
        await Promise.all([
          apiClient.getProject(projectId),
          apiClient.listProjectAssets(projectId),
          apiClient.getProjectAnalysis(projectId),
          apiClient.getProjectTranscripts(projectId),
          apiClient.listEditingPlans(projectId),
          apiClient.listProjectRenderJobs(projectId),
          apiClient.getCopilotHistory(projectId),
          apiClient.getCreativeBrief(projectId),
        ]);

      setProject(proj);
      setAssets(media);
      setCreativeBrief(brief);

      const aMap: Record<string, VideoAnalysis> = {};
      for (const a of analysisRes.analyses) aMap[a.asset_id] = a;
      setAnalysesByAssetId(aMap);

      const tMap: Record<string, TranscriptionRead> = {};
      for (const t of transcriptRes.transcriptions) tMap[t.asset_id] = t;
      setTranscriptsByAssetId(tMap);

      const activePlan =
        plans.find((p) => p.status === "completed" && p.is_active) ??
        plans.find((p) => p.status === "completed") ??
        null;
      setLatestPlanRead(activePlan);
      initFromPlan(projectId, activePlan);
      setRenderJobs(jobs);
      setCopilotMessages(chatHist);
    } finally {
      setLoading(false);
    }
  }, [projectId, initFromPlan]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  // Debounced autosave (1.2s after manual timeline mutations)
  useEffect(() => {
    if (!dirty) return;
    const timer = window.setTimeout(() => {
      void commitSave("Autosaved timeline edit");
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [dirty, planDoc, commitSave]);

  // Poll active render jobs
  const hasActiveRender = useMemo(
    () =>
      renderJobs.some(
        (j) => j.status === "pending" || j.status === "processing"
      ),
    [renderJobs]
  );

  useEffect(() => {
    if (!projectId || !hasActiveRender) return;
    const interval = window.setInterval(async () => {
      try {
        const jobs = await apiClient.listProjectRenderJobs(projectId);
        setRenderJobs(jobs);
      } catch {
        // Ignore transient poll errors
      }
    }, 2000);
    return () => window.clearInterval(interval);
  }, [projectId, hasActiveRender]);

  // Keyboard shortcuts (ignored only while typing in text inputs/textareas/selects)
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      const inputType =
        tag === "INPUT" ? (target as HTMLInputElement).type : "";
      const isTextInput =
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        target?.isContentEditable ||
        (tag === "INPUT" &&
          !["range", "button", "checkbox", "radio"].includes(inputType));
      if (isTextInput) return;

      if (e.code === "Space") {
        e.preventDefault();
        if (!isPlaying && playheadSec >= planDoc.estimated_duration_seconds) {
          setPlayheadSec(0);
        }
        setIsPlaying(!isPlaying);
      } else if (e.code === "ArrowLeft") {
        e.preventDefault();
        const step = e.shiftKey ? 2 : 0.5;
        setPlayheadSec(Math.max(0, playheadSec - step));
      } else if (e.code === "ArrowRight") {
        e.preventDefault();
        const step = e.shiftKey ? 2 : 0.5;
        setPlayheadSec(
          Math.min(planDoc.estimated_duration_seconds, playheadSec + step)
        );
      } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "z") {
        e.preventDefault();
        redo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        undo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c") {
        copySelectedClip();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v") {
        pasteClipboardClip();
      } else if (e.key === "Delete" || e.key === "Backspace") {
        if (selectedItem?.kind === "clip") deleteClip(selectedItem.id);
        if (selectedItem?.kind === "caption") deleteCaption(selectedItem.id);
      } else if (e.key.toLowerCase() === "s" && selectedItem?.kind === "clip") {
        splitClipAtPlayhead(selectedItem.id, playheadSec);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    isPlaying,
    setIsPlaying,
    setPlayheadSec,
    planDoc.estimated_duration_seconds,
    undo,
    redo,
    selectedItem,
    deleteClip,
    deleteCaption,
    splitClipAtPlayhead,
    playheadSec,
    copySelectedClip,
    pasteClipboardClip,
  ]);

  function startResize(side: "left" | "right" | "timeline") {
    const onMove = (ev: MouseEvent) => {
      if (side === "left") {
        setLeftWidth(Math.max(220, Math.min(340, ev.clientX)));
      } else if (side === "right") {
        setRightWidth(Math.max(280, Math.min(460, window.innerWidth - ev.clientX)));
      } else {
        setTimelineHeight(Math.max(220, Math.min(460, window.innerHeight - ev.clientY - 16)));
      }
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  async function handleStartRender(
    planId: string,
    options?: RenderJobCreateInput
  ) {
    let targetPlanId = planId;
    if (dirty || !targetPlanId) {
      const saved = await commitSave("Pre-render save");
      if (saved) targetPlanId = saved.id;
    }
    const created = await apiClient.startRenderJob(targetPlanId, options);
    setRenderJobs((prev) => [created, ...prev]);
  }

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-[#09090b] text-sm text-zinc-400">
        Loading ClipGemini Studio...
      </div>
    );
  }

  const effectivePlanForRender: EditingPlanRead | null = activePlanId
    ? {
        ...(latestPlanRead ?? {
          id: activePlanId,
          project_id: projectId,
          version: activeVersion ?? 1,
          prompt: planDoc.user_prompt,
          editing_style: planDoc.editing_style,
          aspect_ratio: planDoc.aspect_ratio,
          target_duration_seconds: planDoc.target_duration_seconds,
          status: "completed",
          stage: "completed",
          progress_percent: 100,
          summary: planDoc.plan_summary,
          model_used: null,
          error_message: null,
          is_active: true,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }),
        id: activePlanId,
        version: activeVersion ?? 1,
        plan: planDoc,
      }
    : null;

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#09090b] text-zinc-100">
      <StudioToolbar
        projectName={project?.name ?? "ClipGemini Studio"}
        creativeMode={creativeBrief?.creative_mode ?? "viral_reel"}
        leftOpen={leftOpen}
        rightOpen={rightOpen}
        onToggleLeft={() => setLeftOpen((v) => !v)}
        onToggleRight={() => setRightOpen((v) => !v)}
        onOpenCreativeBrief={() => setShowBriefModal(true)}
        onOpenAutoEdit={() => setShowAutoEditModal(true)}
        onOpenExport={() => setShowExportModal(true)}
        onTogglePlay={() => setIsPlaying(!isPlaying)}
      />

      {/* Guided Onboarding Strip for new / empty projects */}
      {!guideDismissed && (assets.length === 0 || planDoc.clips.length === 0) && (
        <div className="mx-2.5 mt-2 flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-500/30 bg-gradient-to-r from-blue-950/40 via-[#111114] to-purple-950/30 px-4 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-4">
            <span className="font-semibold text-blue-300">Quick Start:</span>
            <span
              className={
                assets.length > 0 ? "text-emerald-400 line-through" : "text-zinc-200"
              }
            >
              1. Upload videos, images &amp; audio on the <strong>left</strong>
            </span>
            <span className="text-zinc-600">→</span>
            <span
              className={
                planDoc.clips.length > 0
                  ? "text-emerald-400 line-through"
                  : "text-zinc-200"
              }
            >
              2. Enter your prompt in <strong>Copilot on the right</strong> (or click Auto Create Reel)
            </span>
            <span className="text-zinc-600">→</span>
            <span className="text-zinc-300">
              3. Fine-tune on the <strong>timeline</strong> &amp; Export MP4
            </span>
          </div>
          <button
            type="button"
            onClick={() => setGuideDismissed(true)}
            className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
            title="Dismiss guide"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* 3-Panel Resizable Studio with breathing room & rounded panel frames */}
      <div className="flex min-h-0 flex-1 gap-2 overflow-hidden p-2.5">
        {leftOpen && (
          <>
            <div
              style={{ width: `${leftWidth}px` }}
              className="h-full shrink-0 overflow-hidden rounded-xl border border-zinc-800/80 bg-[#111114]"
            >
              <MediaLibraryPanel
                projectId={projectId}
                assets={assets}
                analysesByAssetId={analysesByAssetId}
                transcriptsByAssetId={transcriptsByAssetId}
                onAssetsChanged={() => void loadWorkspace()}
                onAnalyzeAsset={async (aid) => {
                  const res = await apiClient.analyzeAsset(aid);
                  setAnalysesByAssetId((prev) => ({ ...prev, [aid]: res }));
                }}
                onTranscribeAsset={async (aid) => {
                  const res = await apiClient.transcribeAsset(aid);
                  setTranscriptsByAssetId((prev) => ({ ...prev, [aid]: res }));
                }}
                onPreviewAsset={(asset) => setPreviewAsset(asset)}
              />
            </div>

            <div
              onMouseDown={() => startResize("left")}
              className="w-1 shrink-0 cursor-col-resize rounded-full bg-zinc-800/70 transition-colors hover:bg-blue-500"
            />
          </>
        )}

        {/* Center: Preview (top) + optional Caption Editor + Timeline (bottom) */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-2 overflow-hidden">
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-zinc-800/80 bg-[#0d0d10]">
            <VideoPreviewPanel
              assetsById={assetsById}
              onEditCaption={(captionId) => {
                setSelectedItem({ kind: "caption", id: captionId });
                setShowCaptionsEditor(true);
              }}
            />
          </div>

          {showCaptionsEditor && (
            <div className="shrink-0 overflow-hidden rounded-xl border border-zinc-800/80">
              <CaptionEditorPanel
                transcriptsByAssetId={transcriptsByAssetId}
                onClose={() => setShowCaptionsEditor(false)}
              />
            </div>
          )}

          <div
            onMouseDown={() => startResize("timeline")}
            className="h-1 shrink-0 cursor-row-resize rounded-full bg-zinc-800/70 transition-colors hover:bg-blue-500"
          />

          <div
            style={{ height: `${timelineHeight}px` }}
            className="shrink-0 overflow-hidden rounded-xl border border-zinc-800/80 bg-[#111114]"
          >
            <TimelinePanel
              assetsById={assetsById}
              transcriptsByAssetId={transcriptsByAssetId}
              musicAnalysis={musicAnalysis}
              onOpenCaptionEditor={() => setShowCaptionsEditor(true)}
            />
          </div>
        </div>

        {rightOpen && (
          <>
            <div
              onMouseDown={() => startResize("right")}
              className="w-1 shrink-0 cursor-col-resize rounded-full bg-zinc-800/70 transition-colors hover:bg-blue-500"
            />

            <div
              style={{ width: `${rightWidth}px` }}
              className="h-full shrink-0 overflow-hidden rounded-xl border border-zinc-800/80 bg-[#111114]"
            >
              <CreativeDirectorSidebar
                projectId={projectId}
                creativeMode={creativeBrief?.creative_mode ?? "viral_reel"}
                assets={assets}
                messages={copilotMessages}
                onMessagesChange={setCopilotMessages}
                onAssetsChanged={() => void loadWorkspace()}
              />
            </div>
          </>
        )}
      </div>

      {/* Creative Brief & Mode Modal */}
      {showBriefModal && projectId && creativeBrief && (
        <CreativeBriefModal
          projectId={projectId}
          brief={creativeBrief}
          hasUnsavedTimelineEdits={dirty}
          onUpdated={(updated) => setCreativeBrief(updated)}
          onClose={() => setShowBriefModal(false)}
        />
      )}

      {/* AI Auto Edit / Brand Promo Director Modal */}
      {showAutoEditModal &&
        projectId &&
        (creativeBrief?.creative_mode === "brand_promo" ? (
          <BrandPromoModal
            projectId={projectId}
            assets={assets}
            onCompleted={(result) => {
              setLatestPlanRead(result.plan);
              applyRemotePlan(result.plan);
              setShowAutoEditModal(false);
              if (result.render_job_id) {
                void apiClient
                  .listProjectRenderJobs(projectId)
                  .then(setRenderJobs)
                  .catch(() => {});
                setShowExportModal(true);
              }
            }}
            onClose={() => setShowAutoEditModal(false)}
          />
        ) : (
          <ViralReelModal
            projectId={projectId}
            assets={assets}
            onCompleted={(result) => {
              setLatestPlanRead(result.plan);
              applyRemotePlan(result.plan);
              setShowAutoEditModal(false);
              if (result.render_job_id) {
                void apiClient
                  .listProjectRenderJobs(projectId)
                  .then(setRenderJobs)
                  .catch(() => {});
                setShowExportModal(true);
              }
            }}
            onClose={() => setShowAutoEditModal(false)}
          />
        ))}

      {/* Export / Render Modal */}
      {showExportModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
          <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-lg border border-zinc-800 bg-[#09090b] p-5">
            <div className="mb-4 flex items-center justify-between border-b border-zinc-800 pb-3">
              <h2 className="text-sm font-semibold text-zinc-100">
                Export &amp; Render Video
              </h2>
              <button
                type="button"
                onClick={() => setShowExportModal(false)}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <RenderPanel
              selectedPlan={effectivePlanForRender}
              assets={assets}
              transcriptsByAssetId={transcriptsByAssetId}
              renderJobs={renderJobs}
              onStartRender={handleStartRender}
              onCancelRender={async (jobId) => {
                const updated = await apiClient.cancelRenderJob(jobId);
                setRenderJobs((prev) =>
                  prev.map((j) => (j.id === jobId ? updated : j))
                );
              }}
              onTranscribeAll={async () => {
                const res = await apiClient.transcribeProject(projectId);
                const tMap: Record<string, TranscriptionRead> = {};
                for (const t of res.transcriptions) tMap[t.asset_id] = t;
                setTranscriptsByAssetId(tMap);
              }}
            />
          </div>
        </div>
      )}

      <VideoPreviewModal
        asset={previewAsset}
        onClose={() => setPreviewAsset(null)}
      />
    </div>
  );
}
