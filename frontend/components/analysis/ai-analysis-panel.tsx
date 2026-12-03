"use client";

import { useState } from "react";
import {
  AlertCircle,
  Film,
  Loader2,
  Play,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { MediaAsset } from "@/types/media";
import type { VideoAnalysis } from "@/types/analysis";

interface AiAnalysisPanelProps {
  assets: MediaAsset[];
  analysesByAssetId: Record<string, VideoAnalysis>;
  onAnalyzeAsset: (assetId: string, refresh?: boolean) => Promise<void>;
  onAnalyzeAll: () => Promise<void>;
  onSeekScene: (asset: MediaAsset, startTimeSec: number) => void;
}

function formatTs(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = (seconds % 60).toFixed(1).padStart(4, "0");
  return `${mins}:${secs}`;
}

export function AiAnalysisPanel({
  assets,
  analysesByAssetId,
  onAnalyzeAsset,
  onAnalyzeAll,
  onSeekScene,
}: AiAnalysisPanelProps) {
  const [triggeringAll, setTriggeringAll] = useState(false);
  const [triggeringAssetId, setTriggeringAssetId] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const completedCount = assets.filter(
    (a) => analysesByAssetId[a.id]?.status === "completed"
  ).length;
  const activeCount = assets.filter((a) => {
    const st = analysesByAssetId[a.id]?.status;
    return st === "pending" || st === "processing";
  }).length;

  async function handleAnalyzeAllClick() {
    setTriggeringAll(true);
    setPanelError(null);
    try {
      await onAnalyzeAll();
    } catch (err) {
      setPanelError(
        err instanceof Error ? err.message : "Failed to start project analysis."
      );
    } finally {
      setTriggeringAll(false);
    }
  }

  async function handleSingleAnalyze(assetId: string, refresh = false) {
    setTriggeringAssetId(assetId);
    setPanelError(null);
    try {
      await onAnalyzeAsset(assetId, refresh);
    } catch (err) {
      setPanelError(
        err instanceof Error ? err.message : "Failed to start asset analysis."
      );
    } finally {
      setTriggeringAssetId(null);
    }
  }

  return (
    <section className="space-y-4 border-t border-zinc-800/80 pt-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
            <Sparkles className="h-4 w-4 text-blue-500" />
            AI Video Analysis
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Detect scene boundaries and extract visual insights using Gemini.
            {assets.length > 0 &&
              ` · ${completedCount}/${assets.length} clips analyzed`}
          </p>
        </div>

        {assets.length > 0 && (
          <Button
            size="sm"
            disabled={triggeringAll || activeCount > 0}
            onClick={handleAnalyzeAllClick}
          >
            {triggeringAll || activeCount > 0 ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {activeCount > 0 ? "Analyzing..." : "Analyze All"}
          </Button>
        )}
      </div>

      {panelError && (
        <div className="flex items-center gap-2.5 rounded-lg border border-red-900/60 bg-red-950/40 px-4 py-3 text-xs text-red-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
          <span>{panelError}</span>
        </div>
      )}

      {assets.length === 0 ? (
        <div className="rounded-lg border border-dashed border-zinc-800 bg-[#111114] px-6 py-10 text-center text-xs text-zinc-400">
          Upload video clips above before running AI analysis.
        </div>
      ) : (
        <div className="space-y-4">
          {assets.map((asset) => {
            const analysis = analysesByAssetId[asset.id];
            const isRunning =
              analysis?.status === "pending" ||
              analysis?.status === "processing";
            const isBusy = triggeringAssetId === asset.id || isRunning;

            return (
              <div
                key={asset.id}
                className="rounded-lg border border-zinc-800 bg-[#111114] p-5"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span className="text-sm font-medium text-zinc-100">
                      {asset.original_filename}
                    </span>
                    {!analysis && <Badge variant="muted">Not analyzed</Badge>}
                    {analysis && (
                      <Badge
                        variant={
                          analysis.status === "completed"
                            ? "success"
                            : analysis.status === "failed"
                            ? "muted"
                            : "default"
                        }
                      >
                        {analysis.status}
                      </Badge>
                    )}
                    {analysis?.model_used && (
                      <span className="text-xs text-zinc-500">
                        {analysis.model_used}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    {!analysis && (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={isBusy}
                        onClick={() => handleSingleAnalyze(asset.id, false)}
                      >
                        <Sparkles className="h-3.5 w-3.5" />
                        Analyze
                      </Button>
                    )}
                    {analysis?.status === "failed" && (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={isBusy}
                        onClick={() => handleSingleAnalyze(asset.id, true)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        Retry
                      </Button>
                    )}
                    {analysis?.status === "completed" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={isBusy}
                        onClick={() => handleSingleAnalyze(asset.id, true)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        Re-analyze
                      </Button>
                    )}
                  </div>
                </div>

                {isRunning && analysis && (
                  <div className="mt-4 space-y-2">
                    <div className="flex items-center justify-between text-xs text-zinc-400">
                      <span className="flex items-center gap-1.5">
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-400" />
                        Stage: {analysis.stage.replaceAll("_", " ")}
                      </span>
                      <span>{analysis.progress_percent}%</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                      <div
                        className="h-full bg-blue-500 transition-all duration-200"
                        style={{ width: `${analysis.progress_percent}%` }}
                      />
                    </div>
                  </div>
                )}

                {analysis?.status === "failed" && analysis.error_message && (
                  <div className="mt-3 flex items-center gap-2 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
                    <AlertCircle className="h-3.5 w-3.5 shrink-0 text-red-400" />
                    <span>{analysis.error_message}</span>
                  </div>
                )}

                {analysis?.status === "completed" && (
                  <div className="mt-4 space-y-5 border-t border-zinc-800/80 pt-4">
                    {analysis.summary && (
                      <div>
                        <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-500">
                          Summary
                        </h3>
                        <p className="mt-1 text-sm leading-relaxed text-zinc-200">
                          {analysis.summary}
                        </p>
                      </div>
                    )}

                    <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                      <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                        <span className="text-zinc-500">Environment</span>
                        <p className="mt-1 font-medium text-zinc-200">
                          {analysis.environment || "—"}
                        </p>
                      </div>
                      <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                        <span className="text-zinc-500">Visual Style</span>
                        <p className="mt-1 font-medium text-zinc-200">
                          {analysis.visual_style || "—"}
                        </p>
                      </div>
                      <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                        <span className="text-zinc-500">Camera</span>
                        <p className="mt-1 font-medium text-zinc-200">
                          {analysis.camera_observations || "—"}
                        </p>
                      </div>
                      <div className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3">
                        <span className="text-zinc-500">Mood</span>
                        <p className="mt-1 font-medium text-zinc-200">
                          {analysis.mood || "—"}
                        </p>
                      </div>
                    </div>

                    {(analysis.activities.length > 0 ||
                      analysis.objects.length > 0) && (
                      <div className="flex flex-wrap gap-1.5">
                        {analysis.activities.map((act) => (
                          <Badge key={`act-${act}`} variant="default">
                            {act}
                          </Badge>
                        ))}
                        {analysis.objects.map((obj) => (
                          <Badge key={`obj-${obj}`} variant="muted">
                            {obj}
                          </Badge>
                        ))}
                      </div>
                    )}

                    {analysis.scenes.length > 0 && (
                      <div className="space-y-2">
                        <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-500">
                          Detected Scenes ({analysis.scenes.length})
                        </h3>
                        <div className="space-y-2">
                          {analysis.scenes.map((scene) => (
                            <button
                              key={scene.scene_index}
                              type="button"
                              onClick={() => onSeekScene(asset, scene.start_time)}
                              className="flex w-full items-start gap-3 rounded-md border border-zinc-800/80 bg-[#09090b] p-3 text-left transition-colors hover:border-zinc-700 hover:bg-zinc-900/70"
                            >
                              <div className="relative h-14 w-24 shrink-0 overflow-hidden rounded bg-zinc-900">
                                {asset.has_thumbnail ? (
                                  // eslint-disable-next-line @next/next/no-img-element
                                  <img
                                    src={apiClient.getAssetThumbnailUrl(asset.id)}
                                    alt={`Scene ${scene.scene_index + 1}`}
                                    className="h-full w-full object-cover"
                                  />
                                ) : (
                                  <div className="flex h-full w-full items-center justify-center text-zinc-600">
                                    <Film className="h-4 w-4" />
                                  </div>
                                )}
                                <div className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 transition-opacity hover:opacity-100">
                                  <Play className="h-4 w-4 text-white" />
                                </div>
                              </div>

                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-2 text-xs">
                                  <span className="font-mono font-medium text-blue-400">
                                    {formatTs(scene.start_time)} –{" "}
                                    {formatTs(scene.end_time)}
                                  </span>
                                  <Badge variant="muted">{scene.shot_type}</Badge>
                                </div>
                                <p className="mt-1 text-xs leading-relaxed text-zinc-300">
                                  {scene.description}
                                </p>
                                {scene.activities.length > 0 && (
                                  <p className="mt-1 text-[11px] text-zinc-500">
                                    Activities: {scene.activities.join(", ")}
                                  </p>
                                )}
                              </div>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {analysis.interesting_moments.length > 0 && (
                      <div className="space-y-2">
                        <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-500">
                          Interesting Moments
                        </h3>
                        <div className="grid gap-2 sm:grid-cols-2">
                          {analysis.interesting_moments.map((moment, idx) => {
                            const seekTarget =
                              moment.representative_timestamp ??
                              moment.start_time;
                            return (
                              <button
                                key={`${moment.start_time}-${moment.end_time}-${idx}`}
                                type="button"
                                onClick={() => onSeekScene(asset, seekTarget)}
                                className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3 text-left transition-colors hover:border-zinc-700 hover:bg-zinc-900/70"
                              >
                                <div className="flex items-center justify-between text-xs">
                                  <span className="font-mono text-blue-400">
                                    {formatTs(moment.start_time)} –{" "}
                                    {formatTs(moment.end_time)}
                                    {moment.representative_timestamp != null && (
                                      <span className="ml-1.5 text-zinc-500">
                                        (at {formatTs(moment.representative_timestamp)})
                                      </span>
                                    )}
                                  </span>
                                  <span className="text-zinc-400">
                                    Score:{" "}
                                    {Math.round(
                                      moment.visual_importance_score * 100
                                    )}
                                    %
                                  </span>
                                </div>
                                <p className="mt-1 text-xs font-medium text-zinc-200">
                                  {moment.description}
                                </p>
                                <p className="mt-0.5 text-[11px] text-zinc-400">
                                  {moment.reason}
                                </p>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
