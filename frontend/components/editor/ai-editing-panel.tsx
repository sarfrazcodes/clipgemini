"use client";

import { useMemo, useState } from "react";
import {
  AlertCircle,
  Clock,
  Film,
  History,
  Loader2,
  Play,
  RefreshCw,
  Scissors,
  Sparkles,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import { RenderPanel } from "@/components/editor/render-panel";
import type { MediaAsset } from "@/types/media";
import type { VideoAnalysis } from "@/types/analysis";
import type {
  AspectRatioOption,
  EditingPlanGenerateInput,
  EditingPlanRead,
} from "@/types/editing-plan";
import type {
  RenderJobCreateInput,
  RenderJobRead,
} from "@/types/render";
import type { TranscriptionRead } from "@/types/transcription";
import { cn } from "@/lib/utils";

const DURATION_PRESETS = [15, 30, 45, 60] as const;
const ASPECT_RATIOS: { value: AspectRatioOption; label: string }[] = [
  { value: "9:16", label: "9:16 Vertical" },
  { value: "16:9", label: "16:9 Landscape" },
  { value: "1:1", label: "1:1 Square" },
];
const STYLE_PRESETS = [
  "Cinematic",
  "Energetic",
  "Storytelling",
  "Minimal",
  "Documentary",
  "Promotional",
  "Social media",
] as const;

interface AiEditingPanelProps {
  assets: MediaAsset[];
  analysesByAssetId: Record<string, VideoAnalysis>;
  transcriptsByAssetId: Record<string, TranscriptionRead>;
  plans: EditingPlanRead[];
  renderJobs: RenderJobRead[];
  onGeneratePlan: (input: EditingPlanGenerateInput) => Promise<void>;
  onAnalyzeAll: () => Promise<void>;
  onTranscribeAll: () => Promise<void>;
  onSeekClip: (asset: MediaAsset, startTimeSec: number) => void;
  onStartRender: (
    planId: string,
    options?: RenderJobCreateInput
  ) => Promise<void>;
  onCancelRender: (renderJobId: string) => Promise<void>;
}

function formatTs(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = (seconds % 60).toFixed(1).padStart(4, "0");
  return `${mins}:${secs}`;
}

export function AiEditingPanel({
  assets,
  analysesByAssetId,
  transcriptsByAssetId,
  plans,
  renderJobs,
  onGeneratePlan,
  onAnalyzeAll,
  onTranscribeAll,
  onSeekClip,
  onStartRender,
  onCancelRender,
}: AiEditingPanelProps) {
  const [prompt, setPrompt] = useState("");
  const [durationPreset, setDurationPreset] = useState<number | "custom">(30);
  const [customDuration, setCustomDuration] = useState("25");
  const [aspectRatio, setAspectRatio] = useState<AspectRatioOption>("9:16");
  const [editingStyle, setEditingStyle] = useState("Cinematic");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);

  const assetById = useMemo(() => {
    const map: Record<string, MediaAsset> = {};
    for (const a of assets) map[a.id] = a;
    return map;
  }, [assets]);

  const unanalyzedAssets = useMemo(
    () =>
      assets.filter((a) => analysesByAssetId[a.id]?.status !== "completed"),
    [assets, analysesByAssetId]
  );

  const activeJob = plans.find(
    (p) => p.status === "pending" || p.status === "processing"
  );

  const displayedPlan = useMemo(() => {
    if (selectedPlanId) {
      const found = plans.find((p) => p.id === selectedPlanId);
      if (found) return found;
    }
    return (
      plans.find((p) => p.status === "completed" && p.is_active) ??
      plans.find((p) => p.status === "completed") ??
      plans[0] ??
      null
    );
  }, [plans, selectedPlanId]);

  const targetDurationSeconds =
    durationPreset === "custom"
      ? Math.max(2, Number(customDuration) || 30)
      : durationPreset;

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = prompt.trim();
    if (trimmed.length < 3) {
      setError("Please describe the video you want to create.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await onGeneratePlan({
        prompt: trimmed,
        target_duration_seconds: targetDurationSeconds,
        aspect_ratio: aspectRatio,
        editing_style: editingStyle,
      });
      setSelectedPlanId(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to generate editing plan."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="space-y-6 border-t border-zinc-800/80 pt-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
            <Scissors className="h-4 w-4 text-blue-500" />
            AI Editing Plan Generator
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Describe your target video in natural language to assemble a
            validated, versioned cut plan.
          </p>
        </div>
        {plans.length > 0 && (
          <Badge variant="default">{plans.length} revision(s)</Badge>
        )}
      </div>

      {assets.length === 0 ? (
        <div className="rounded-lg border border-dashed border-zinc-800 bg-[#111114] px-6 py-10 text-center text-xs text-zinc-400">
          Upload and analyze at least one video clip before generating an
          editing plan.
        </div>
      ) : (
        <div className="space-y-6">
          {unanalyzedAssets.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-900/60 bg-amber-950/30 px-4 py-3 text-xs text-amber-200">
              <span>
                {unanalyzedAssets.length} clip(s) still need completed AI
                analysis before plan generation:{" "}
                {unanalyzedAssets.map((a) => a.original_filename).join(", ")}.
              </span>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() => void onAnalyzeAll()}
              >
                <Sparkles className="h-3.5 w-3.5" />
                Analyze All
              </Button>
            </div>
          )}

          <form
            onSubmit={handleSubmit}
            className="space-y-4 rounded-lg border border-zinc-800 bg-[#111114] p-5"
          >
            <div>
              <label
                htmlFor="editing-prompt"
                className="mb-1.5 block text-xs font-medium text-zinc-300"
              >
                Editing Instruction
              </label>
              <textarea
                id="editing-prompt"
                rows={3}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="e.g., Create a 30-second cinematic travel reel. Start with an establishing shot, highlight the most dynamic moments, and keep smooth pacing for Instagram Reels."
                className="w-full resize-none rounded-md border border-zinc-800 bg-[#09090b] px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-blue-500 focus:outline-none"
              />
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <div>
                <span className="mb-1.5 block text-xs font-medium text-zinc-400">
                  Target Duration
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {DURATION_PRESETS.map((sec) => (
                    <button
                      key={sec}
                      type="button"
                      onClick={() => setDurationPreset(sec)}
                      className={cn(
                        "rounded border px-2.5 py-1 text-xs transition-colors",
                        durationPreset === sec
                          ? "border-blue-500 bg-blue-600/20 text-blue-300"
                          : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
                      )}
                    >
                      {sec}s
                    </button>
                  ))}
                  <button
                    type="button"
                    onClick={() => setDurationPreset("custom")}
                    className={cn(
                      "rounded border px-2.5 py-1 text-xs transition-colors",
                      durationPreset === "custom"
                        ? "border-blue-500 bg-blue-600/20 text-blue-300"
                        : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
                    )}
                  >
                    Custom
                  </button>
                </div>
                {durationPreset === "custom" && (
                  <input
                    type="number"
                    min={2}
                    max={600}
                    value={customDuration}
                    onChange={(e) => setCustomDuration(e.target.value)}
                    className="mt-2 w-28 rounded border border-zinc-800 bg-[#09090b] px-2.5 py-1 text-xs text-zinc-100 focus:border-blue-500 focus:outline-none"
                  />
                )}
              </div>

              <div>
                <span className="mb-1.5 block text-xs font-medium text-zinc-400">
                  Aspect Ratio
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {ASPECT_RATIOS.map((ratio) => (
                    <button
                      key={ratio.value}
                      type="button"
                      onClick={() => setAspectRatio(ratio.value)}
                      className={cn(
                        "rounded border px-2.5 py-1 text-xs transition-colors",
                        aspectRatio === ratio.value
                          ? "border-blue-500 bg-blue-600/20 text-blue-300"
                          : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
                      )}
                    >
                      {ratio.label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label
                  htmlFor="editing-style"
                  className="mb-1.5 block text-xs font-medium text-zinc-400"
                >
                  Editing Style
                </label>
                <select
                  id="editing-style"
                  value={editingStyle}
                  onChange={(e) => setEditingStyle(e.target.value)}
                  className="w-full rounded-md border border-zinc-800 bg-[#09090b] px-3 py-1.5 text-xs text-zinc-100 focus:border-blue-500 focus:outline-none"
                >
                  {STYLE_PRESETS.map((style) => (
                    <option key={style} value={style}>
                      {style}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {error && (
              <div className="flex items-center gap-2 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
                <AlertCircle className="h-3.5 w-3.5 shrink-0 text-red-400" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex items-center justify-between pt-1">
              <span className="text-xs text-zinc-500">
                Output: {aspectRatio} · {targetDurationSeconds}s target ·{" "}
                {editingStyle}
              </span>
              <Button
                type="submit"
                size="sm"
                disabled={
                  submitting || Boolean(activeJob) || unanalyzedAssets.length > 0
                }
              >
                {submitting || activeJob ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : plans.length > 0 ? (
                  <RefreshCw className="h-3.5 w-3.5" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                {activeJob
                  ? "Generating Plan..."
                  : plans.length > 0
                  ? "Regenerate Plan"
                  : "Generate Editing Plan"}
              </Button>
            </div>
          </form>

          {activeJob && (
            <div className="space-y-2 rounded-lg border border-zinc-800 bg-[#111114] p-4">
              <div className="flex items-center justify-between text-xs text-zinc-300">
                <span className="flex items-center gap-1.5">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-400" />
                  Generating Revision v{activeJob.version} ·{" "}
                  {activeJob.stage.replaceAll("_", " ")}
                </span>
                <span>{activeJob.progress_percent}%</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                <div
                  className="h-full bg-blue-500 transition-all duration-200"
                  style={{ width: `${activeJob.progress_percent}%` }}
                />
              </div>
            </div>
          )}

          {displayedPlan && displayedPlan.status === "failed" && (
            <div className="flex items-center gap-2 rounded-lg border border-red-900/60 bg-red-950/40 p-4 text-xs text-red-300">
              <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
              <span>
                Revision v{displayedPlan.version} failed:{" "}
                {displayedPlan.error_message || "Unknown error"}
              </span>
            </div>
          )}

          {displayedPlan?.status === "completed" && displayedPlan.plan && (
            <div className="space-y-5 rounded-lg border border-zinc-800 bg-[#111114] p-5">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-zinc-800/80 pb-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <Badge variant="success">
                      Revision v{displayedPlan.version}
                    </Badge>
                    <Badge variant="default">
                      {displayedPlan.plan.aspect_ratio} ({displayedPlan.plan.width}×
                      {displayedPlan.plan.height} @ {displayedPlan.plan.target_fps}fps)
                    </Badge>
                    <Badge variant="muted">
                      {displayedPlan.plan.editing_style}
                    </Badge>
                  </div>
                  <p className="pt-1 text-sm text-zinc-100">
                    {displayedPlan.plan.plan_summary}
                  </p>
                  <p className="text-xs text-zinc-400">
                    {displayedPlan.plan.storytelling_approach}
                  </p>
                </div>

                <div className="rounded-md border border-zinc-800 bg-[#09090b] px-4 py-2.5 text-right">
                  <div className="flex items-center justify-end gap-1.5 text-xs text-zinc-400">
                    <Clock className="h-3.5 w-3.5" />
                    Estimated Duration
                  </div>
                  <div className="mt-0.5 font-mono text-base font-semibold text-zinc-100">
                    {displayedPlan.plan.estimated_duration_seconds.toFixed(1)}s{" "}
                    <span className="text-xs font-normal text-zinc-500">
                      / {displayedPlan.plan.target_duration_seconds.toFixed(0)}s
                    </span>
                  </div>
                </div>
              </div>

              {displayedPlan.plan.insufficient_footage_notice && (
                <div className="rounded-md border border-amber-900/60 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                  {displayedPlan.plan.insufficient_footage_notice}
                </div>
              )}

              <div>
                <h3 className="mb-3 text-xs font-medium uppercase tracking-wider text-zinc-500">
                  Timeline Sequence ({displayedPlan.plan.clips.length} clips)
                </h3>
                <div className="flex gap-3 overflow-x-auto pb-2">
                  {displayedPlan.plan.clips.map((clip) => {
                    const sourceAsset = assetById[clip.asset_id];
                    return (
                      <button
                        key={`${clip.sequence_index}-${clip.candidate_id}`}
                        type="button"
                        onClick={() => {
                          if (sourceAsset) {
                            onSeekClip(sourceAsset, clip.source_start_sec);
                          }
                        }}
                        className="flex w-60 shrink-0 flex-col overflow-hidden rounded-md border border-zinc-800 bg-[#09090b] text-left transition-colors hover:border-zinc-700"
                      >
                        <div className="relative aspect-video w-full bg-zinc-950">
                          {sourceAsset?.has_thumbnail ? (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img
                              src={apiClient.getAssetThumbnailUrl(sourceAsset.id)}
                              alt={clip.original_filename}
                              className="h-full w-full object-cover"
                            />
                          ) : (
                            <div className="flex h-full w-full items-center justify-center text-zinc-600">
                              <Film className="h-5 w-5" />
                            </div>
                          )}
                          <span className="absolute top-2 left-2 rounded bg-black/80 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-blue-400">
                            #{clip.sequence_index + 1}
                          </span>
                          <span className="absolute right-2 bottom-2 rounded bg-black/80 px-1.5 py-0.5 font-mono text-[11px] text-zinc-100">
                            {clip.clip_duration_seconds.toFixed(1)}s
                          </span>
                          <div className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 transition-opacity hover:opacity-100">
                            <Play className="h-5 w-5 text-white" />
                          </div>
                        </div>

                        <div className="space-y-1 p-3">
                          <p className="truncate text-xs font-medium text-zinc-200">
                            {clip.original_filename || clip.asset_id}
                          </p>
                          <p className="font-mono text-[11px] text-blue-400">
                            {formatTs(clip.source_start_sec)} –{" "}
                            {formatTs(clip.source_end_sec)}
                          </p>
                          <p className="line-clamp-2 text-[11px] leading-relaxed text-zinc-400">
                            {clip.selection_reason}
                          </p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid gap-3 text-xs sm:grid-cols-3">
                <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                  <span className="text-zinc-500">Pacing</span>
                  <p className="mt-1 text-zinc-200">
                    {displayedPlan.plan.recommendations.pacing || "—"}
                  </p>
                </div>
                <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                  <span className="text-zinc-500">Opening Strategy</span>
                  <p className="mt-1 text-zinc-200">
                    {displayedPlan.plan.recommendations.opening_strategy || "—"}
                  </p>
                </div>
                <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                  <span className="text-zinc-500">Ending Strategy</span>
                  <p className="mt-1 text-zinc-200">
                    {displayedPlan.plan.recommendations.ending_strategy || "—"}
                  </p>
                </div>
              </div>
            </div>
          )}

          {plans.length > 0 && (
            <div className="rounded-lg border border-zinc-800 bg-[#111114] p-4">
              <h3 className="mb-3 flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-zinc-500">
                <History className="h-3.5 w-3.5" />
                Revision History
              </h3>
              <div className="space-y-1.5">
                {plans.map((rev) => (
                  <button
                    key={rev.id}
                    type="button"
                    onClick={() => setSelectedPlanId(rev.id)}
                    className={cn(
                      "flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left text-xs transition-colors",
                      displayedPlan?.id === rev.id
                        ? "border-blue-500/60 bg-blue-950/20 text-zinc-100"
                        : "border-zinc-800/80 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
                    )}
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className="font-mono font-semibold text-zinc-200">
                        v{rev.version}
                      </span>
                      <span className="truncate">{rev.prompt}</span>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Badge
                        variant={
                          rev.status === "completed" ? "success" : "muted"
                        }
                      >
                        {rev.status}
                      </Badge>
                      <span className="text-[11px] text-zinc-500">
                        {new Date(rev.created_at).toLocaleTimeString()}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          <RenderPanel
            selectedPlan={displayedPlan}
            assets={assets}
            transcriptsByAssetId={transcriptsByAssetId}
            renderJobs={renderJobs}
            onStartRender={onStartRender}
            onCancelRender={onCancelRender}
            onTranscribeAll={onTranscribeAll}
          />
        </div>
      )}
    </section>
  );
}
