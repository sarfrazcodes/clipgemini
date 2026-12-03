"use client";

import { useMemo, useState } from "react";
import {
  AlertCircle,
  Captions,
  Download,
  Film,
  Loader2,
  Mic,
  Play,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { EditingPlanRead } from "@/types/editing-plan";
import type { MediaAsset } from "@/types/media";
import type {
  CaptionScriptOption,
  RenderJobCreateInput,
  RenderJobRead,
  SubtitlePosition,
  SubtitlePreset,
} from "@/types/render";
import type { TranscriptionRead } from "@/types/transcription";

interface RenderPanelProps {
  selectedPlan: EditingPlanRead | null;
  assets: MediaAsset[];
  transcriptsByAssetId: Record<string, TranscriptionRead>;
  renderJobs: RenderJobRead[];
  onStartRender: (
    planId: string,
    options?: RenderJobCreateInput
  ) => Promise<void>;
  onCancelRender: (renderJobId: string) => Promise<void>;
  onTranscribeAll: () => Promise<void>;
}

function formatSize(bytes: number | null): string {
  if (!bytes) return "—";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function RenderPanel({
  selectedPlan,
  assets,
  transcriptsByAssetId,
  renderJobs,
  onStartRender,
  onCancelRender,
  onTranscribeAll,
}: RenderPanelProps) {
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);

  const [captionsEnabled, setCaptionsEnabled] = useState(false);
  const [preset, setPreset] = useState<SubtitlePreset>("classic");
  const [fontSize, setFontSize] = useState(48);
  const [position, setPosition] = useState<SubtitlePosition>("bottom");
  const [captionScript, setCaptionScript] =
    useState<CaptionScriptOption>("auto");

  const assetById = useMemo(() => {
    const map: Record<string, MediaAsset> = {};
    for (const a of assets) map[a.id] = a;
    return map;
  }, [assets]);

  const missingTranscriptAssets = useMemo(() => {
    if (!captionsEnabled || !selectedPlan?.plan) return [];
    const seen = new Set<string>();
    const missing: MediaAsset[] = [];
    for (const clip of selectedPlan.plan.clips) {
      if (seen.has(clip.asset_id)) continue;
      seen.add(clip.asset_id);
      const asset = assetById[clip.asset_id];
      if (!asset || !asset.audio_codec) continue;
      const st = transcriptsByAssetId[asset.id]?.status;
      if (
        st !== "completed" &&
        st !== "no_audio" &&
        st !== "no_speech_detected"
      ) {
        missing.push(asset);
      }
    }
    return missing;
  }, [captionsEnabled, selectedPlan, assetById, transcriptsByAssetId]);

  const canRender =
    selectedPlan !== null &&
    selectedPlan.status === "completed" &&
    selectedPlan.plan !== null &&
    selectedPlan.plan.clips.length > 0;

  const activeJob = renderJobs.find(
    (j) => j.status === "pending" || j.status === "processing"
  );

  const displayedCompletedJob =
    (selectedJobId
      ? renderJobs.find(
          (j) => j.id === selectedJobId && j.status === "completed"
        )
      : null) ??
    renderJobs.find((j) => j.status === "completed") ??
    null;

  const latestJob = renderJobs[0] ?? null;

  async function handleRenderClick() {
    if (!selectedPlan || !canRender) return;
    setSubmitting(true);
    setError(null);
    try {
      await onStartRender(selectedPlan.id, {
        captions_enabled: captionsEnabled,
        subtitle_style: captionsEnabled
          ? {
              preset,
              font_size: fontSize,
              position,
              primary_color: "#FFFFFF",
              outline_color: "#000000",
              background_color: "#000000",
              include_speaker_labels: false,
              caption_script: captionScript,
            }
          : null,
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start video render."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancelClick(jobId: string) {
    setCancelling(true);
    setError(null);
    try {
      await onCancelRender(jobId);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to cancel render job."
      );
    } finally {
      setCancelling(false);
    }
  }

  return (
    <div className="space-y-5 rounded-lg border border-zinc-800 bg-[#111114] p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h3 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <Film className="h-4 w-4 text-blue-500" />
            Export &amp; Video Rendering
          </h3>
          {canRender && selectedPlan?.plan ? (
            <p className="mt-1 text-xs text-zinc-400">
              Ready to render Revision v{selectedPlan.version} ·{" "}
              {selectedPlan.plan.aspect_ratio} ({selectedPlan.plan.width}×
              {selectedPlan.plan.height}) ·{" "}
              {selectedPlan.plan.estimated_duration_seconds.toFixed(1)}s ·{" "}
              {selectedPlan.plan.clips.length} clip(s) · Hard cuts only
            </p>
          ) : (
            <p className="mt-1 text-xs text-zinc-400">
              Select a completed editing plan revision to render an MP4 export.
            </p>
          )}
        </div>

        <Button
          type="button"
          size="sm"
          disabled={
            !canRender ||
            submitting ||
            Boolean(activeJob) ||
            missingTranscriptAssets.length > 0
          }
          onClick={handleRenderClick}
        >
          {submitting || activeJob ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Play className="h-3.5 w-3.5" />
          )}
          {activeJob ? "Rendering..." : "RENDER VIDEO"}
        </Button>
      </div>

      {canRender && (
        <div className="space-y-3 rounded-md border border-zinc-800/80 bg-[#09090b] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs font-medium text-zinc-200">
              <input
                type="checkbox"
                checked={captionsEnabled}
                onChange={(e) => setCaptionsEnabled(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-900"
              />
              <Captions className="h-3.5 w-3.5 text-blue-400" />
              Include synchronized subtitles
            </label>
          </div>

          {captionsEnabled && (
            <div className="space-y-3 pt-1">
              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">
                    Caption Text Format
                  </label>
                  <select
                    value={captionScript}
                    onChange={(e) =>
                      setCaptionScript(e.target.value as CaptionScriptOption)
                    }
                    className="w-full rounded border border-zinc-800 bg-[#111114] px-2.5 py-1.5 text-xs text-zinc-100"
                  >
                    <option value="auto">
                      Auto (Roman Hindi when Hindi)
                    </option>
                    <option value="roman">Roman Hindi (Hinglish)</option>
                    <option value="original">Original Script</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">
                    Subtitle Style
                  </label>
                  <select
                    value={preset}
                    onChange={(e) =>
                      setPreset(e.target.value as SubtitlePreset)
                    }
                    className="w-full rounded border border-zinc-800 bg-[#111114] px-2.5 py-1.5 text-xs text-zinc-100"
                  >
                    <option value="classic">Classic (White + Outline)</option>
                    <option value="modern">Modern (Bold + Dark Box)</option>
                    <option value="minimal">Minimal (Clean White)</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">
                    Font Size
                  </label>
                  <select
                    value={fontSize}
                    onChange={(e) => setFontSize(Number(e.target.value))}
                    className="w-full rounded border border-zinc-800 bg-[#111114] px-2.5 py-1.5 text-xs text-zinc-100"
                  >
                    <option value={36}>Small (36px)</option>
                    <option value={48}>Medium (48px)</option>
                    <option value={60}>Large (60px)</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">
                    Position
                  </label>
                  <select
                    value={position}
                    onChange={(e) =>
                      setPosition(e.target.value as SubtitlePosition)
                    }
                    className="w-full rounded border border-zinc-800 bg-[#111114] px-2.5 py-1.5 text-xs text-zinc-100"
                  >
                    <option value="bottom">Bottom</option>
                    <option value="center">Center</option>
                    <option value="top">Top</option>
                  </select>
                </div>
              </div>

              <div className="flex h-16 items-center justify-center rounded border border-zinc-800 bg-zinc-950 px-4">
                <span
                  className={
                    preset === "modern"
                      ? "rounded bg-black/80 px-2.5 py-1 font-bold text-white"
                      : preset === "classic"
                      ? "font-bold text-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.95)]"
                      : "text-white/95"
                  }
                  style={{ fontSize: `${Math.round(fontSize * 0.35)}px` }}
                >
                  {captionScript === "original"
                    ? "Original script caption preview"
                    : "Mera sanam aa raha hai (Roman Hindi)"}
                </span>
              </div>

              {missingTranscriptAssets.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-900/60 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                  <span>
                    Missing transcripts for:{" "}
                    {missingTranscriptAssets
                      .map((a) => a.original_filename)
                      .join(", ")}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => void onTranscribeAll()}
                  >
                    <Mic className="h-3.5 w-3.5" />
                    Transcribe All
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-red-400" />
          <span>{error}</span>
        </div>
      )}

      {activeJob && (
        <div className="space-y-2.5 rounded-md border border-zinc-800 bg-[#09090b] p-4">
          <div className="flex items-center justify-between gap-3 text-xs">
            <span className="flex items-center gap-2 text-zinc-200">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-400" />
              <span className="font-medium capitalize">{activeJob.status}</span>
              <span className="text-zinc-400">
                · {activeJob.stage.replaceAll("_", " ")}
              </span>
            </span>
            <div className="flex items-center gap-3">
              <span className="font-mono text-blue-400">
                {activeJob.progress_percent}%
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={cancelling}
                onClick={() => handleCancelClick(activeJob.id)}
                className="h-7 px-2 text-xs text-zinc-400 hover:text-red-400"
              >
                <X className="h-3.5 w-3.5" />
                Cancel
              </Button>
            </div>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
            <div
              className="h-full bg-blue-500 transition-all duration-200"
              style={{ width: `${activeJob.progress_percent}%` }}
            />
          </div>
        </div>
      )}

      {latestJob && latestJob.status === "failed" && !activeJob && (
        <div className="flex items-center gap-2 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-red-400" />
          <span>
            Latest render failed: {latestJob.error_message || "Unknown error"}
          </span>
        </div>
      )}

      {displayedCompletedJob && (
        <div className="space-y-4 border-t border-zinc-800/80 pt-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant="success">Export Ready</Badge>
              {displayedCompletedJob.captions_enabled && (
                <Badge variant="default">Subtitled</Badge>
              )}
              <span className="text-zinc-300">
                {displayedCompletedJob.output_width}×
                {displayedCompletedJob.output_height}
              </span>
              <span className="text-zinc-500">·</span>
              <span className="text-zinc-300">
                {displayedCompletedJob.output_duration?.toFixed(1) ?? "—"}s
              </span>
              <span className="text-zinc-500">·</span>
              <span className="text-zinc-300">
                {formatSize(displayedCompletedJob.output_file_size)}
              </span>
            </div>

            <a
              href={apiClient.getRenderDownloadUrl(displayedCompletedJob.id)}
              download={
                displayedCompletedJob.output_filename ?? "clipgemini.mp4"
              }
            >
              <Button type="button" size="sm" variant="secondary">
                <Download className="h-3.5 w-3.5" />
                Download MP4
              </Button>
            </a>
          </div>

          <div className="overflow-hidden rounded-md border border-zinc-800 bg-black">
            <video
              key={displayedCompletedJob.id}
              src={apiClient.getRenderPreviewUrl(displayedCompletedJob.id)}
              controls
              preload="metadata"
              className="max-h-[420px] w-full"
            />
          </div>
        </div>
      )}

      {renderJobs.length > 0 && (
        <div className="space-y-2 border-t border-zinc-800/80 pt-4">
          <h4 className="text-xs font-medium uppercase tracking-wider text-zinc-500">
            Render History ({renderJobs.length})
          </h4>
          <div className="space-y-1.5">
            {renderJobs.map((job) => (
              <div
                key={job.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-zinc-800/80 bg-[#09090b] px-3 py-2 text-xs"
              >
                <div className="flex items-center gap-2.5">
                  <Badge
                    variant={
                      job.status === "completed"
                        ? "success"
                        : job.status === "processing" || job.status === "pending"
                        ? "default"
                        : "muted"
                    }
                  >
                    {job.status}
                  </Badge>
                  {job.captions_enabled && (
                    <Badge variant="muted">Subtitles</Badge>
                  )}
                  <span className="font-mono text-zinc-400">
                    {job.id.slice(0, 8)}
                  </span>
                  {job.output_duration != null && (
                    <span className="text-zinc-400">
                      {job.output_duration.toFixed(1)}s
                    </span>
                  )}
                  <span className="text-zinc-500">
                    {new Date(job.created_at).toLocaleTimeString()}
                  </span>
                </div>

                {job.status === "completed" && (
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => setSelectedJobId(job.id)}
                      className="h-7 px-2 text-xs"
                    >
                      Preview
                    </Button>
                    <a
                      href={apiClient.getRenderDownloadUrl(job.id)}
                      download={job.output_filename ?? "clipgemini.mp4"}
                      className="text-blue-400 hover:underline"
                    >
                      Download
                    </a>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
