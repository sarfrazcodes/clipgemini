"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  Bot,
  Clapperboard,
  Download,
  ExternalLink,
  Film,
  Image as ImageIcon,
  Layers,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Wand2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { CopilotPanel } from "@/components/studio/copilot-panel";
import { ApiError, apiClient } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type {
  DirectorLifecycleStatus,
  MotionRecipeDefinition,
  ReferenceReelStatusResponse,
  StockCandidateItem,
  StockCreditsManifestResponse,
  StockProviderStatus,
  StockQuerySuggestion,
  StructuredErrorDetails,
} from "@/types/cloud-ai";
import type { CopilotMessageRead } from "@/types/copilot";
import type { CreativeMode } from "@/types/creative-brief";
import type { MediaAsset } from "@/types/media";

type RightTab = "copilot" | "reference" | "stock" | "storyboard";

interface CreativeDirectorSidebarProps {
  projectId: string;
  creativeMode?: CreativeMode;
  assets: MediaAsset[];
  messages: CopilotMessageRead[];
  onMessagesChange: React.Dispatch<React.SetStateAction<CopilotMessageRead[]>>;
  onAssetsChanged: () => void;
}

export function CreativeDirectorSidebar({
  projectId,
  creativeMode = "viral_reel",
  assets,
  messages,
  onMessagesChange,
  onAssetsChanged,
}: CreativeDirectorSidebarProps) {
  const [tab, setTab] = useState<RightTab>("copilot");
  const { planDoc, applyRemotePlan } = useStudioStore();

  // Reference Reel state
  const [refStatus, setRefStatus] = useState<ReferenceReelStatusResponse | null>(null);
  const [analyzingRef, setAnalyzingRef] = useState(false);
  const [refError, setRefError] = useState<string | null>(null);

  // Stock Discovery state
  const [providers, setProviders] = useState<StockProviderStatus[]>([]);
  const [suggestedQueries, setSuggestedQueries] = useState<StockQuerySuggestion[]>([]);
  const [stockQuery, setStockQuery] = useState("");
  const [stockMediaType, setStockMediaType] = useState<"all" | "video" | "image">("all");
  const [stockOrient, setStockOrient] = useState<"all" | "portrait" | "landscape">("all");
  const [stockResults, setStockResults] = useState<StockCandidateItem[]>([]);
  const [searchingStock, setSearchingStock] = useState(false);
  const [importingId, setImportingId] = useState<string | null>(null);
  const [stockError, setStockError] = useState<string | null>(null);
  const [creditsManifest, setCreditsManifest] =
    useState<StockCreditsManifestResponse | null>(null);

  // Creative Director launch
  const [directing, setDirecting] = useState(false);
  const [pipelineMode, setPipelineMode] = useState<"ffmpeg" | "hyperframes_hybrid">("ffmpeg");
  const [lifecycleStatus, setLifecycleStatus] = useState<DirectorLifecycleStatus | null>(null);
  const [lastDirectorMode, setLastDirectorMode] = useState<"guided" | "auto">("guided");
  const [directorNotice, setDirectorNotice] = useState<string | null>(null);
  const [directorError, setDirectorError] = useState<{
    message: string;
    details?: StructuredErrorDetails;
  } | null>(null);
  const [motionRecipes, setMotionRecipes] = useState<MotionRecipeDefinition[]>([]);

  const firstVideoId =
    assets.find(
      (a) => a.content_type.startsWith("video/") && a.asset_role !== "reference_reel"
    )?.id ?? null;

  useEffect(() => {
    let active = true;
    Promise.all([
      apiClient.getReferenceReel(projectId).catch(() => null),
      apiClient.listStockProviders().catch(() => []),
      apiClient.getStockCredits(projectId).catch(() => null),
      apiClient.listMotionRecipes().catch(() => []),
    ]).then(([refRes, provs, creds, recipes]) => {
      if (!active) return;
      if (refRes) setRefStatus(refRes);
      setProviders(provs);
      if (creds) setCreditsManifest(creds);
      if (recipes) setMotionRecipes(recipes);
    });
    return () => {
      active = false;
    };
  }, [projectId]);

  async function handleAnalyzeReference() {
    setAnalyzingRef(true);
    setRefError(null);
    try {
      const res = await apiClient.analyzeReferenceReel(projectId, true);
      setRefStatus(res);
    } catch (err) {
      setRefError(
        err instanceof Error ? err.message : "Failed to analyze reference reel."
      );
    } finally {
      setAnalyzingRef(false);
    }
  }

  async function handleSuggestStockQueries() {
    setStockError(null);
    try {
      const list = await apiClient.suggestStockQueries(
        projectId,
        planDoc.user_prompt || ""
      );
      setSuggestedQueries(list);
      if (list[0]?.query && !stockQuery) {
        setStockQuery(list[0].query);
      }
    } catch (err) {
      setStockError(
        err instanceof Error ? err.message : "Failed to suggest stock queries."
      );
    }
  }

  async function handleSearchStock(qOverride?: string) {
    const q = (qOverride ?? stockQuery).trim();
    if (q.length < 2) return;
    setSearchingStock(true);
    setStockError(null);
    try {
      const res = await apiClient.searchStockMedia(projectId, {
        query: q,
        media_type: stockMediaType,
        orientation: stockOrient,
        limit: 8,
      });
      setStockResults(res.results);
      if (res.provider_warnings.length > 0) {
        setStockError(res.provider_warnings.join(" | "));
      }
    } catch (err) {
      setStockError(
        err instanceof Error ? err.message : "Stock search failed."
      );
    } finally {
      setSearchingStock(false);
    }
  }

  async function handleAddStockAsset(item: StockCandidateItem) {
    const key = `${item.provider}:${item.provider_asset_id}`;
    setImportingId(key);
    setStockError(null);
    try {
      await apiClient.selectStockMedia(projectId, item, "stock_media");
      const creds = await apiClient.getStockCredits(projectId).catch(() => null);
      if (creds) setCreditsManifest(creds);
      onAssetsChanged();
    } catch (err) {
      setStockError(
        err instanceof Error ? err.message : "Failed to import stock asset."
      );
    } finally {
      setImportingId(null);
    }
  }

  async function handleRunCreativeDirector(mode: "guided" | "auto") {
    setDirecting(true);
    setLastDirectorMode(mode);
    setLifecycleStatus("executing");
    setDirectorNotice(null);
    setDirectorError(null);
    try {
      const res = await apiClient.runCreativeDirector(projectId, {
        prompt:
          planDoc.user_prompt ||
          "Direct a cohesive edit using our strongest source footage and reference style.",
        mode,
        aspect_ratio:
          planDoc.aspect_ratio === "16:9" || planDoc.aspect_ratio === "1:1"
            ? planDoc.aspect_ratio
            : "9:16",
        target_duration_seconds: planDoc.target_duration_seconds || 30,
        editing_style: creativeMode,
        allow_stock_media: mode === "auto",
        use_reference_style: Boolean(refStatus?.style_profile?.status === "completed"),
        pipeline_mode: pipelineMode,
      });
      applyRemotePlan(res.plan);
      setLifecycleStatus(res.lifecycle_status || "applied");
      if (res.suggested_stock_queries.length > 0) {
        setSuggestedQueries(res.suggested_stock_queries);
      }
      const warnSuffix = res.warnings.length ? ` · ${res.warnings[0]}` : "";
      setDirectorNotice(
        `Plan v${res.plan.version} (${res.lifecycle_status})${
          res.reference_inspired ? " · Ref-style" : ""
        }${warnSuffix}`
      );
      onAssetsChanged();
    } catch (err) {
      setLifecycleStatus("failed");
      if (err instanceof ApiError) {
        setDirectorError({ message: err.message, details: err.details });
      } else {
        setDirectorError({
          message: err instanceof Error ? err.message : "Creative Director run failed.",
        });
      }
    } finally {
      setDirecting(false);
    }
  }

  function handleDownloadCreditsJson() {
    if (!creditsManifest) return;
    const blob = new Blob([JSON.stringify(creditsManifest, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `clipgemini-stock-credits-${projectId.slice(0, 8)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  const profileJson = refStatus?.style_profile?.profile_json;

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[#111114]">
      {/* Right Panel Mode Tabs */}
      <div className="grid shrink-0 grid-cols-4 border-b border-zinc-800 bg-[#0d0d11] text-[10px] font-medium">
        {(
          [
            { id: "copilot", label: "Copilot", icon: Bot },
            { id: "reference", label: "Reference", icon: Clapperboard },
            { id: "stock", label: "Stock", icon: Search },
            { id: "storyboard", label: "Story", icon: Layers },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`flex items-center justify-center gap-1 border-b-2 py-2.5 transition-colors ${
                active
                  ? "border-blue-500 text-zinc-100"
                  : "border-transparent text-zinc-500 hover:text-zinc-300"
              }`}
            >
              <Icon className="h-3 w-3" />
              {item.label}
            </button>
          );
        })}
      </div>

      {/* Director Quick Bar */}
      <div className="shrink-0 border-b border-zinc-800/70 bg-zinc-950/60 px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-medium text-zinc-400">
              AI Creative Director
            </span>
            {lifecycleStatus && (
              <span
                className={`rounded-full px-1.5 py-0.5 font-mono text-[9px] uppercase ${
                  lifecycleStatus === "failed"
                    ? "bg-red-950/60 text-red-300"
                    : lifecycleStatus === "executing"
                      ? "bg-amber-950/60 text-amber-300"
                      : "bg-emerald-950/60 text-emerald-300"
                }`}
              >
                {lifecycleStatus}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <select
              aria-label="Render Pipeline Mode"
              value={pipelineMode}
              onChange={(e) =>
                setPipelineMode(
                  e.target.value === "hyperframes_hybrid" ? "hyperframes_hybrid" : "ffmpeg"
                )
              }
              className="h-6 rounded border border-zinc-800 bg-[#09090b] px-1 text-[9px] text-zinc-300"
            >
              <option value="ffmpeg">FFmpeg Engine</option>
              <option value="hyperframes_hybrid">HyperFrames Hybrid</option>
            </select>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={directing}
              onClick={() => void handleRunCreativeDirector("guided")}
              className="h-6 px-2 text-[10px]"
            >
              {directing ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Sparkles className="h-3 w-3" />
              )}
              Guided Plan
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={directing}
              onClick={() => void handleRunCreativeDirector("auto")}
              className="h-6 bg-blue-600 px-2 text-[10px] text-white hover:bg-blue-500"
            >
              <Wand2 className="h-3 w-3" />
              Auto Direct
            </Button>
          </div>
        </div>
        {directorNotice && (
          <p className="mt-1 break-words text-[10px] text-blue-300">{directorNotice}</p>
        )}
        {directorError && (
          <div className="mt-2 space-y-1.5 rounded-lg border border-red-900/60 bg-red-950/40 p-2 text-[10px] text-red-200">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-start gap-1.5 min-w-0">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-400" />
                <span className="break-words font-medium">{directorError.message}</span>
              </div>
              <button
                type="button"
                disabled={directing}
                onClick={() => void handleRunCreativeDirector(lastDirectorMode)}
                className="shrink-0 rounded bg-red-900/60 px-2 py-0.5 text-[9px] font-semibold text-red-100 hover:bg-red-800"
              >
                Retry
              </button>
            </div>
            {directorError.details?.correlation_id && (
              <div className="font-mono text-[9px] text-red-300/80">
                corr={directorError.details.correlation_id} · schema=v
                {directorError.details.schema_version ?? "2.0"} · model=
                {directorError.details.model_name ?? "gemini"}
              </div>
            )}
            {directorError.details?.validation_errors &&
              directorError.details.validation_errors.length > 0 && (
                <ul className="max-h-28 space-y-1 overflow-y-auto rounded bg-black/40 p-1.5 font-mono text-[9px] text-red-300">
                  {directorError.details.validation_errors.map((ve, i) => (
                    <li key={`${ve.field_location}-${i}`} className="break-words">
                      <span className="text-amber-300">{ve.field_location}</span> [{ve.expected_type} vs{" "}
                      {ve.actual_value_type}]: {ve.message}
                    </li>
                  ))}
                </ul>
              )}
          </div>
        )}
      </div>

      {/* Tab Body */}
      <div className="min-h-0 flex-1 overflow-hidden">
        {tab === "copilot" && (
          <CopilotPanel
            projectId={projectId}
            creativeMode={creativeMode}
            defaultVideoAssetId={firstVideoId}
            messages={messages}
            onMessagesChange={onMessagesChange}
          />
        )}

        {tab === "reference" && (
          <div className="h-full space-y-3 overflow-y-auto p-3 text-xs">
            {!refStatus?.reference_asset ? (
              <div className="rounded-xl border border-zinc-800 bg-[#09090b] p-4 text-center">
                <Clapperboard className="mx-auto h-6 w-6 text-zinc-500" />
                <p className="mt-2 font-medium text-zinc-200">No Reference Reel</p>
                <p className="mt-1 text-[11px] text-zinc-400">
                  Upload a reference video in the left Media panel under the{" "}
                  <strong>Reference</strong> tab to extract its pacing, typography,
                  and transition style.
                </p>
              </div>
            ) : (
              <>
                <div className="rounded-xl border border-zinc-800 bg-[#09090b] p-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-zinc-100">
                        {refStatus.reference_asset.original_filename}
                      </p>
                      <p className="mt-0.5 text-[10px] text-zinc-400">
                        {refStatus.reference_asset.duration_seconds?.toFixed(1) ?? "?"}s ·{" "}
                        {refStatus.reference_asset.resolution ?? "—"} · Style Guide Only
                      </p>
                    </div>
                    <Button
                      size="sm"
                      disabled={analyzingRef}
                      onClick={() => void handleAnalyzeReference()}
                      className="h-7 px-2.5 text-[11px]"
                    >
                      {analyzingRef ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        "Analyze Style"
                      )}
                    </Button>
                  </div>
                  {refError && (
                    <p className="mt-2 text-[11px] text-red-400">{refError}</p>
                  )}
                </div>

                {refStatus.style_profile?.status === "completed" && profileJson ? (
                  <div className="space-y-2.5">
                    {refStatus.style_profile.human_summary && (
                      <div className="rounded-xl border border-blue-500/30 bg-blue-950/20 p-3 text-[11px] leading-relaxed text-zinc-200">
                        <div className="mb-1 font-semibold text-blue-300">
                          Reference Breakdown
                        </div>
                        {refStatus.style_profile.human_summary}
                      </div>
                    )}
                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-2.5">
                        <div className="text-[10px] text-zinc-500">Avg Shot</div>
                        <div className="mt-0.5 font-medium text-zinc-100">
                          {profileJson.editing_rhythm?.average_shot_duration_seconds?.toFixed(
                            2
                          ) ?? "—"}
                          s
                        </div>
                      </div>
                      <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-2.5">
                        <div className="text-[10px] text-zinc-500">Cuts / Min</div>
                        <div className="mt-0.5 font-medium text-zinc-100">
                          {profileJson.editing_rhythm?.cuts_per_minute ?? "—"}
                        </div>
                      </div>
                      <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-2.5">
                        <div className="text-[10px] text-zinc-500">Hook Duration</div>
                        <div className="mt-0.5 font-medium text-zinc-100">
                          {profileJson.editing_rhythm?.opening_hook_duration_seconds ?? "—"}
                          s
                        </div>
                      </div>
                      <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-2.5">
                        <div className="text-[10px] text-zinc-500">Audio BPM</div>
                        <div className="mt-0.5 font-medium text-zinc-100">
                          {profileJson.audio_pacing?.estimated_bpm ?? "N/A"}
                        </div>
                      </div>
                    </div>
                    {profileJson.camera_movement?.dominant_movements?.length ? (
                      <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-2.5">
                        <div className="text-[10px] text-zinc-500">Camera &amp; Motion</div>
                        <p className="mt-1 text-[11px] text-zinc-200">
                          {profileJson.camera_movement.dominant_movements.join(", ")}
                        </p>
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <p className="text-[11px] text-zinc-400">
                    Click <strong>Analyze Style</strong> to extract shots, camera motion,
                    typography hierarchy, and rhythm from this reference reel.
                  </p>
                )}
              </>
            )}
          </div>
        )}

        {tab === "stock" && (
          <div className="flex h-full flex-col overflow-hidden p-3 text-xs">
            {/* Provider Configuration Status */}
            <div className="mb-2 flex flex-wrap gap-1.5">
              {providers.map((p) => (
                <span
                  key={p.provider}
                  className={`rounded-full border px-2 py-0.5 text-[10px] ${
                    p.configured
                      ? "border-emerald-700/50 bg-emerald-950/30 text-emerald-300"
                      : "border-zinc-800 bg-zinc-900 text-zinc-500"
                  }`}
                >
                  {p.provider}: {p.configured ? "Ready" : "No Key"}
                </span>
              ))}
            </div>

            <div className="flex gap-1.5">
              <input
                type="text"
                value={stockQuery}
                onChange={(e) => setStockQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void handleSearchStock();
                }}
                placeholder="Search licensed B-roll..."
                className="min-w-0 flex-1 rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 py-1.5 text-xs text-zinc-100 placeholder:text-zinc-600"
              />
              <Button
                size="sm"
                disabled={searchingStock}
                onClick={() => void handleSearchStock()}
                className="h-8 px-2.5 text-xs"
              >
                {searchingStock ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
              </Button>
            </div>

            <div className="mt-2 flex items-center justify-between gap-2">
              <div className="flex gap-1.5">
                <select
                  value={stockMediaType}
                  onChange={(e) =>
                    setStockMediaType(e.target.value as "all" | "video" | "image")
                  }
                  className="rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-[10px] text-zinc-200"
                >
                  <option value="all">Videos + Photos</option>
                  <option value="video">Videos only</option>
                  <option value="image">Photos only</option>
                </select>
                <select
                  value={stockOrient}
                  onChange={(e) =>
                    setStockOrient(e.target.value as "all" | "portrait" | "landscape")
                  }
                  className="rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-[10px] text-zinc-200"
                >
                  <option value="all">Any Ratio</option>
                  <option value="portrait">Portrait (9:16)</option>
                  <option value="landscape">Landscape (16:9)</option>
                </select>
              </div>
              <button
                type="button"
                onClick={() => void handleSuggestStockQueries()}
                className="text-[10px] text-blue-400 hover:text-blue-300"
              >
                AI Suggest Queries
              </button>
            </div>

            {suggestedQueries.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {suggestedQueries.slice(0, 4).map((sq) => (
                  <button
                    key={sq.query}
                    type="button"
                    onClick={() => {
                      setStockQuery(sq.query);
                      void handleSearchStock(sq.query);
                    }}
                    className="rounded-full border border-zinc-800 bg-[#09090b] px-2 py-0.5 text-[10px] text-zinc-300 hover:border-blue-500"
                  >
                    {sq.query}
                  </button>
                ))}
              </div>
            )}

            {stockError && (
              <div className="mt-2 flex items-start gap-1.5 rounded-lg border border-red-900/50 bg-red-950/30 p-2 text-[10px] text-red-300">
                <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" />
                <span>{stockError}</span>
              </div>
            )}

            <div className="mt-2.5 min-h-0 flex-1 space-y-2 overflow-y-auto">
              {stockResults.map((item) => {
                const k = `${item.provider}:${item.provider_asset_id}`;
                return (
                  <div
                    key={k}
                    className="rounded-xl border border-zinc-800 bg-[#09090b] p-2.5"
                  >
                    <div className="flex gap-2.5">
                      <div className="flex h-12 w-16 shrink-0 items-center justify-center overflow-hidden rounded border border-zinc-800 bg-zinc-900">
                        {item.preview_url ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img
                            src={item.preview_url}
                            alt={item.title}
                            className="h-full w-full object-cover"
                          />
                        ) : item.media_type === "video" ? (
                          <Film className="h-4 w-4 text-blue-400" />
                        ) : (
                          <ImageIcon className="h-4 w-4 text-purple-400" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[11px] font-medium text-zinc-100">
                          {item.title}
                        </p>
                        <p className="truncate text-[10px] text-zinc-400">
                          {item.provider} · {item.creator} · {item.license_name}
                        </p>
                        <div className="mt-1.5 flex items-center justify-between gap-2">
                          <a
                            href={item.source_url || item.preview_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-0.5 text-[10px] text-zinc-400 hover:text-zinc-200"
                          >
                            Source <ExternalLink className="h-2.5 w-2.5" />
                          </a>
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={importingId === k}
                            onClick={() => void handleAddStockAsset(item)}
                            className="h-6 px-2 text-[10px]"
                          >
                            {importingId === k ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <>
                                <Plus className="h-3 w-3" /> Add to Project
                              </>
                            )}
                          </Button>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {tab === "storyboard" && (
          <div className="h-full space-y-3 overflow-y-auto p-3 text-xs">
            <div className="rounded-xl border border-zinc-800 bg-[#09090b] p-3">
              <div className="font-semibold text-zinc-100">Creative Direction Summary</div>
              <p className="mt-1 text-[11px] text-zinc-400">
                {planDoc.plan_summary || "No active editing plan yet. Use Guided Plan or Copilot."}
              </p>
              {planDoc.recommendations?.opening_strategy && (
                <p className="mt-2 text-[11px] text-zinc-300">
                  <strong>Hook:</strong> {planDoc.recommendations.opening_strategy}
                </p>
              )}
              {planDoc.recommendations?.ending_strategy && (
                <p className="mt-1 text-[11px] text-zinc-300">
                  <strong>Ending:</strong> {planDoc.recommendations.ending_strategy}
                </p>
              )}
            </div>

            <div className="space-y-1.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                Timeline Storyboard ({planDoc.clips.length} clips)
              </div>
              {planDoc.clips.map((c, idx) => (
                <div
                  key={c.id}
                  className="rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2"
                >
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-medium text-zinc-100">
                      #{idx + 1} {c.original_filename || c.asset_id.slice(0, 8)}
                    </span>
                    <span className="font-mono text-[10px] text-zinc-400">
                      {c.clip_duration_seconds.toFixed(1)}s · {c.motion?.effect || "static"}
                    </span>
                  </div>
                  {c.selection_reason && (
                    <p className="mt-0.5 text-[10px] text-zinc-400">{c.selection_reason}</p>
                  )}
                </div>
              ))}
            </div>

              {planDoc.overlay_graphics && planDoc.overlay_graphics.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                    Motion Graphics Overlays ({planDoc.overlay_graphics.length})
                  </div>
                  {planDoc.overlay_graphics.map((og) => (
                    <div
                      key={og.id}
                      className="rounded-lg border border-blue-500/30 bg-blue-950/20 px-3 py-2"
                    >
                      <div className="flex items-center justify-between text-[10px]">
                        <span className="font-semibold text-blue-300">
                          {og.recipe_id.replace(/_/g, " ")}
                        </span>
                        <span className="font-mono text-zinc-400">
                          {og.start_time.toFixed(1)}s–{og.end_time.toFixed(1)}s
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] font-medium text-zinc-100">
                        {og.metric_value ? `${og.metric_value} · ` : ""}
                        {og.title}
                      </p>
                    </div>
                  ))}
                </div>
              )}

              {motionRecipes.length > 0 && (
                <div className="rounded-xl border border-zinc-800 bg-[#09090b] p-3">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                    Shot &amp; Motion Recipes ({motionRecipes.length})
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {motionRecipes.slice(0, 6).map((mr) => (
                      <span
                        key={mr.recipe_id}
                        title={mr.recommended_for}
                        className="rounded-full border border-zinc-800 bg-zinc-900 px-2 py-0.5 text-[9px] text-zinc-300"
                      >
                        {mr.title}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {creditsManifest && creditsManifest.total_external_assets > 0 && (
              <div className="rounded-xl border border-zinc-800 bg-[#09090b] p-3">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-zinc-100">
                    Stock Attribution Credits ({creditsManifest.total_external_assets})
                  </span>
                  <button
                    type="button"
                    onClick={handleDownloadCreditsJson}
                    className="inline-flex items-center gap-1 text-[10px] text-blue-400 hover:text-blue-300"
                  >
                    <Download className="h-3 w-3" /> Export JSON
                  </button>
                </div>
                <div className="mt-2 space-y-1.5">
                  {creditsManifest.credits.map((cr) => (
                    <div key={cr.id} className="text-[10px] text-zinc-400">
                      {cr.provider} · {cr.creator} · {cr.license_name}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
