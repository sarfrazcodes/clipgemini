"use client";

import { useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Clapperboard,
  FileAudio,
  Film,
  Image as ImageIcon,
  Loader2,
  Mic,
  Plus,
  Search,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient, type UploadRequestHandle } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type { VideoAnalysis } from "@/types/analysis";
import { ASSET_ROLE_OPTIONS } from "@/types/creative-brief";
import type { MediaAsset } from "@/types/media";
import type { TranscriptionRead } from "@/types/transcription";
import { cn } from "@/lib/utils";

type MediaTab = "source" | "reference" | "stock" | "image" | "audio" | "generated";

interface MediaLibraryPanelProps {
  projectId: string;
  assets: MediaAsset[];
  analysesByAssetId: Record<string, VideoAnalysis>;
  transcriptsByAssetId: Record<string, TranscriptionRead>;
  onAssetsChanged: () => void;
  onAnalyzeAsset: (assetId: string) => Promise<void>;
  onTranscribeAsset: (assetId: string) => Promise<void>;
  onPreviewAsset: (asset: MediaAsset) => void;
}

function getAssetType(asset: MediaAsset): "video" | "image" | "audio" {
  if (asset.media_type) return asset.media_type;
  if (asset.content_type.startsWith("image/")) return "image";
  if (asset.content_type.startsWith("audio/")) return "audio";
  return "video";
}

function formatDur(sec: number | null): string {
  if (sec == null) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function MediaLibraryPanel({
  projectId,
  assets,
  analysesByAssetId,
  transcriptsByAssetId,
  onAssetsChanged,
  onAnalyzeAsset,
  onTranscribeAsset,
  onPreviewAsset,
}: MediaLibraryPanelProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const refInputRef = useRef<HTMLInputElement | null>(null);
  const activeUploadRef = useRef<UploadRequestHandle | { abort: () => void } | null>(null);
  const [tab, setTab] = useState<MediaTab>("source");
  const [query, setQuery] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadingName, setUploadingName] = useState("");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [analyzingAll, setAnalyzingAll] = useState(false);
  const [inspectedAssetId, setInspectedAssetId] = useState<string | null>(null);

  const {
    planDoc,
    selectedItem,
    addAssetToTimeline,
    updateClip,
    deleteClip,
    duplicateClip,
  } = useStudioStore();

  const referenceAssets = useMemo(
    () => assets.filter((a) => a.asset_role === "reference_reel"),
    [assets]
  );

  const filteredAssets = useMemo(() => {
    const q = query.trim().toLowerCase();
    return assets.filter((a) => {
      const kind = getAssetType(a);
      const role = a.asset_role || "other";
      if (tab === "reference") {
        if (role !== "reference_reel") return false;
      } else {
        if (role === "reference_reel") return false;
        if (tab === "source" && kind !== "video") return false;
        if (tab === "stock" && role !== "stock_media") return false;
        if (tab === "image" && kind !== "image") return false;
        if (tab === "audio" && kind !== "audio") return false;
        if (tab === "generated" && role !== "narration") return false;
      }
      if (q && !a.original_filename.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [assets, tab, query]);

  const selectedClip = useMemo(() => {
    if (selectedItem?.kind !== "clip") return null;
    return planDoc.clips.find((c) => c.id === selectedItem.id) ?? null;
  }, [selectedItem, planDoc.clips]);

  const inspectedAsset = useMemo(() => {
    const targetId = selectedClip?.asset_id ?? inspectedAssetId;
    return assets.find((a) => a.id === targetId) ?? null;
  }, [assets, selectedClip, inspectedAssetId]);

  async function handleFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setUploading(true);
    setUploadError(null);
    try {
      for (const file of Array.from(files)) {
        setUploadingName(file.name);
        setUploadProgress(0);
        const handle = apiClient.uploadProjectAsset(
          projectId,
          file,
          (pct) => setUploadProgress(pct),
          file.type.startsWith("video/") ? "raw_footage" : undefined
        );
        activeUploadRef.current = handle;
        await handle.promise;
      }
      onAssetsChanged();
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      activeUploadRef.current = null;
      setUploading(false);
      setUploadingName("");
      setUploadProgress(0);
    }
  }

  async function handleReferenceUpload(files: FileList | null) {
    const file = files?.[0];
    if (!file) return;
    setUploading(true);
    setUploadingName(file.name);
    setUploadError(null);
    try {
      const handle = apiClient.uploadReferenceReel(projectId, file, (pct) =>
        setUploadProgress(pct)
      );
      activeUploadRef.current = handle;
      await handle.promise;
      setTab("reference");
      onAssetsChanged();
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : "Reference reel upload failed."
      );
    } finally {
      activeUploadRef.current = null;
      setUploading(false);
      setUploadingName("");
      setUploadProgress(0);
    }
  }

  async function handleAnalyzeAll() {
    setAnalyzingAll(true);
    setUploadError(null);
    try {
      await apiClient.analyzeProject(projectId);
      onAssetsChanged();
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : "Failed to start batch analysis."
      );
    } finally {
      setAnalyzingAll(false);
    }
  }

  async function handleMoveAsset(assetId: string, delta: -1 | 1) {
    const idx = assets.findIndex((a) => a.id === assetId);
    const target = idx + delta;
    if (idx < 0 || target < 0 || target >= assets.length) return;
    const ids = assets.map((a) => a.id);
    const [moved] = ids.splice(idx, 1);
    ids.splice(target, 0, moved);
    await apiClient.reorderProjectAssets(projectId, ids);
    onAssetsChanged();
  }

  async function handleDeleteUnused(assetId: string) {
    const inUse = planDoc.clips.some((c) => c.asset_id === assetId);
    if (inUse) {
      setUploadError("Remove clip from timeline before deleting its source asset.");
      return;
    }
    try {
      await apiClient.deleteAsset(assetId);
      onAssetsChanged();
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[#111114]">
      <div className="border-b border-zinc-800 p-3">
        <div className="flex items-center justify-between gap-1">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
            Media
          </h2>
          <div className="flex items-center gap-1">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={analyzingAll}
              onClick={() => void handleAnalyzeAll()}
              title="Analyze all source videos"
              className="h-7 px-1.5 text-[10px] text-emerald-400 hover:text-emerald-300"
            >
              {analyzingAll ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Sparkles className="h-3 w-3" />
              )}
              Analyze All
            </Button>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              className="h-7 px-2 text-xs"
            >
              {uploading ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <UploadCloud className="h-3 w-3" />
              )}
              Import
            </Button>
          </div>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".mp4,.mov,.webm,.mkv,.jpg,.jpeg,.png,.webp,.mp3,.wav,.aac,.m4a"
            className="hidden"
            onChange={(e) => {
              void handleFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <input
            ref={refInputRef}
            type="file"
            accept=".mp4,.mov,.webm,.mkv,video/*"
            className="hidden"
            onChange={(e) => {
              void handleReferenceUpload(e.target.files);
              e.target.value = "";
            }}
          />
        </div>

        {uploading && (
          <div className="mt-2 space-y-1">
            <div className="flex items-center justify-between text-[10px] text-zinc-400">
              <span className="truncate">{uploadingName || "Uploading..."}</span>
              <div className="flex items-center gap-2">
                <span>{uploadProgress}%</span>
                <button
                  type="button"
                  onClick={() => activeUploadRef.current?.abort()}
                  className="text-amber-400 hover:text-amber-300"
                >
                  Cancel
                </button>
              </div>
            </div>
            <div className="h-1 w-full overflow-hidden rounded bg-zinc-800">
              <div
                className="h-full bg-blue-500"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          </div>
        )}

        {uploadError && (
          <p className="mt-2 text-[11px] text-red-400">{uploadError}</p>
        )}

        <div className="relative mt-2.5">
          <Search className="absolute top-2 left-2.5 h-3.5 w-3.5 text-zinc-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search media..."
            className="w-full rounded border border-zinc-800 bg-[#09090b] py-1.5 pr-2.5 pl-8 text-xs text-zinc-200 placeholder:text-zinc-600 focus:border-blue-500 focus:outline-none"
          />
        </div>

        <div className="mt-2 grid grid-cols-3 gap-1 text-[10px]">
          {(
            [
              { id: "source", label: "Source" },
              { id: "reference", label: `Ref (${referenceAssets.length})` },
              { id: "stock", label: "Stock" },
              { id: "image", label: "Images" },
              { id: "audio", label: "Audio" },
              { id: "generated", label: "AI Gen" },
            ] as { id: MediaTab; label: string }[]
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={cn(
                "rounded py-1 transition-colors",
                tab === t.id
                  ? "bg-zinc-800 font-medium text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-300"
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div
        className="flex-1 space-y-2 overflow-y-auto p-2.5"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          if (e.dataTransfer.files?.length) {
            e.preventDefault();
            void handleFiles(e.dataTransfer.files);
          }
        }}
      >
        {tab === "reference" && (
          <div className="mb-2 rounded-lg border border-amber-500/30 bg-amber-950/20 p-2.5 text-[10px] text-amber-200">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1 font-semibold">
                <Clapperboard className="h-3 w-3" /> Style Reference Only
              </span>
              <Button
                size="sm"
                variant="outline"
                disabled={uploading}
                onClick={() => refInputRef.current?.click()}
                className="h-6 px-2 text-[10px]"
              >
                {referenceAssets.length > 0 ? "Replace Ref" : "Add Reference"}
              </Button>
            </div>
            <p className="mt-1 text-zinc-300">
              Pixels &amp; audio are never placed on the source timeline.
            </p>
          </div>
        )}
        {filteredAssets.length === 0 ? (
          <div className="rounded border border-dashed border-zinc-800 p-4 text-center text-xs text-zinc-500">
            {tab === "reference"
              ? "Upload a reference reel to learn its editing style."
              : "Drop videos, images, or audio here to import."}
          </div>
        ) : (
          filteredAssets.map((asset) => {
            const kind = getAssetType(asset);
            const analysis = analysesByAssetId[asset.id];
            const transcript = transcriptsByAssetId[asset.id];

            return (
              <div
                key={asset.id}
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData("application/x-clipgemini-asset-id", asset.id);
                }}
                onClick={() => setInspectedAssetId(asset.id)}
                className={cn(
                  "group cursor-pointer rounded-md border p-2 transition-colors",
                  inspectedAsset?.id === asset.id
                    ? "border-blue-500/60 bg-zinc-900"
                    : "border-zinc-800/80 bg-[#09090b] hover:border-zinc-700"
                )}
              >
                <div className="flex items-center gap-2.5">
                  <div className="relative h-11 w-16 shrink-0 overflow-hidden rounded bg-zinc-900">
                    {asset.has_thumbnail ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={apiClient.getAssetThumbnailUrl(asset.id)}
                        alt={asset.original_filename}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center text-zinc-600">
                        {kind === "audio" ? (
                          <FileAudio className="h-4 w-4" />
                        ) : kind === "image" ? (
                          <ImageIcon className="h-4 w-4" />
                        ) : (
                          <Film className="h-4 w-4" />
                        )}
                      </div>
                    )}
                    <span className="absolute right-0.5 bottom-0.5 rounded bg-black/80 px-1 text-[9px] text-zinc-200">
                      {formatDur(asset.duration_seconds)}
                    </span>
                  </div>

                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-medium text-zinc-200">
                      {asset.original_filename}
                    </p>
                    <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px] text-zinc-500">
                      <span className="uppercase">{kind}</span>
                      {asset.resolution && <span>· {asset.resolution}</span>}
                      {asset.orientation && (
                        <span>· {asset.orientation}</span>
                      )}
                      <span>
                        · {(asset.file_size_bytes / (1024 * 1024)).toFixed(1)}MB
                      </span>
                      {asset.has_audio === false && kind === "video" && (
                        <span>· Silent</span>
                      )}
                      {analysis?.status === "completed" && (
                        <span className="text-emerald-400">· AI</span>
                      )}
                      {transcript?.status === "completed" && (
                        <span className="text-blue-400">· CC</span>
                      )}
                    </div>
                    <select
                      value={asset.asset_role || "other"}
                      onClick={(e) => e.stopPropagation()}
                      onChange={async (e) => {
                        const nextRole = e.target.value;
                        await apiClient.updateAssetRole(asset.id, nextRole);
                        onAssetsChanged();
                      }}
                      className="mt-1 w-full rounded border border-zinc-800 bg-[#111114] px-1.5 py-0.5 text-[10px] text-zinc-300"
                    >
                      {ASSET_ROLE_OPTIONS.map((r) => (
                        <option key={r.value} value={r.value}>
                          Role: {r.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="flex shrink-0 flex-col gap-0.5">
                    {asset.asset_role !== "reference_reel" && (
                      <>
                        <button
                          type="button"
                          title="Add to timeline"
                          onClick={(e) => {
                            e.stopPropagation();
                            addAssetToTimeline(asset);
                          }}
                          className="rounded bg-zinc-800 p-1 text-zinc-300 hover:bg-blue-600 hover:text-white"
                        >
                          <Plus className="h-3 w-3" />
                        </button>
                        <div className="flex gap-0.5">
                          <button
                            type="button"
                            title="Move up"
                            onClick={(e) => {
                              e.stopPropagation();
                              void handleMoveAsset(asset.id, -1);
                            }}
                            className="rounded p-0.5 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
                          >
                            <ArrowUp className="h-2.5 w-2.5" />
                          </button>
                          <button
                            type="button"
                            title="Move down"
                            onClick={(e) => {
                              e.stopPropagation();
                              void handleMoveAsset(asset.id, 1);
                            }}
                            className="rounded p-0.5 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
                          >
                            <ArrowDown className="h-2.5 w-2.5" />
                          </button>
                        </div>
                      </>
                    )}
                    <button
                      type="button"
                      title={
                        asset.asset_role === "reference_reel"
                          ? "Remove reference reel"
                          : "Remove unused asset"
                      }
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteUnused(asset.id);
                      }}
                      className="rounded p-1 text-zinc-600 hover:bg-zinc-800 hover:text-red-400"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Contextual Property / Media Inspector */}
      {(selectedClip || inspectedAsset) && (
        <div className="max-h-64 shrink-0 space-y-2.5 overflow-y-auto border-t border-zinc-800 bg-[#0d0d10] p-3 text-xs">
          {selectedClip ? (
            <>
              <div className="flex items-center justify-between">
                <span className="font-semibold text-zinc-200">
                  Clip Inspector
                </span>
                <div className="flex gap-1">
                  <button
                    type="button"
                    onClick={() => duplicateClip(selectedClip.id)}
                    className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-700"
                  >
                    Duplicate
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteClip(selectedClip.id)}
                    className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-red-400 hover:bg-red-950"
                  >
                    Delete
                  </button>
                </div>
              </div>
              <p className="truncate text-[11px] text-zinc-400">
                {selectedClip.original_filename}
              </p>
              <div className="grid grid-cols-2 gap-2">
                <label className="space-y-1">
                  <span className="text-[10px] text-zinc-500">Start (s)</span>
                  <input
                    type="number"
                    step="0.1"
                    min={0}
                    value={selectedClip.source_start_sec}
                    onChange={(e) =>
                      updateClip(selectedClip.id, {
                        source_start_sec: Math.max(0, Number(e.target.value)),
                      })
                    }
                    className="w-full rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-xs text-zinc-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10px] text-zinc-500">End (s)</span>
                  <input
                    type="number"
                    step="0.1"
                    min={selectedClip.source_start_sec + 0.1}
                    value={selectedClip.source_end_sec}
                    onChange={(e) =>
                      updateClip(selectedClip.id, {
                        source_end_sec: Math.max(
                          selectedClip.source_start_sec + 0.1,
                          Number(e.target.value)
                        ),
                      })
                    }
                    className="w-full rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-xs text-zinc-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10px] text-zinc-500">
                    Speed ({selectedClip.playback_speed}x)
                  </span>
                  <input
                    type="range"
                    min={0.5}
                    max={2}
                    step={0.1}
                    value={selectedClip.playback_speed}
                    onChange={(e) =>
                      updateClip(selectedClip.id, {
                        playback_speed: Number(e.target.value),
                      })
                    }
                    className="w-full"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10px] text-zinc-500">
                    Volume ({Math.round(selectedClip.volume * 100)}%)
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={2}
                    step={0.1}
                    value={selectedClip.volume}
                    onChange={(e) =>
                      updateClip(selectedClip.id, {
                        volume: Number(e.target.value),
                      })
                    }
                    className="w-full"
                  />
                </label>
              </div>
              <div className="flex items-center justify-between pt-1">
                <label className="flex items-center gap-1.5 text-[11px] text-zinc-300">
                  <input
                    type="checkbox"
                    checked={selectedClip.muted}
                    onChange={(e) =>
                      updateClip(selectedClip.id, { muted: e.target.checked })
                    }
                  />
                  Mute audio
                </label>
                <label className="flex items-center gap-1.5 text-[11px] text-zinc-300">
                  <input
                    type="checkbox"
                    checked={selectedClip.enabled}
                    onChange={(e) =>
                      updateClip(selectedClip.id, { enabled: e.target.checked })
                    }
                  />
                  Enabled
                </label>
              </div>
            </>
          ) : (
            inspectedAsset && (
              <>
                <div className="flex items-center justify-between">
                  <span className="truncate font-semibold text-zinc-200">
                    {inspectedAsset.original_filename}
                  </span>
                  <button
                    type="button"
                    onClick={() => onPreviewAsset(inspectedAsset)}
                    className="text-[11px] text-blue-400 hover:underline"
                  >
                    Preview
                  </button>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => void onAnalyzeAsset(inspectedAsset.id)}
                    className="h-6 px-2 text-[11px]"
                  >
                    <Sparkles className="h-3 w-3" />
                    {analysesByAssetId[inspectedAsset.id]?.status === "completed"
                      ? "Analyzed"
                      : "Analyze"}
                  </Button>
                  {inspectedAsset.audio_codec && (
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => void onTranscribeAsset(inspectedAsset.id)}
                      className="h-6 px-2 text-[11px]"
                    >
                      <Mic className="h-3 w-3" />
                      {transcriptsByAssetId[inspectedAsset.id]?.status ===
                      "completed"
                        ? "Transcribed"
                        : "Transcribe"}
                    </Button>
                  )}
                </div>
                {analysesByAssetId[inspectedAsset.id]?.summary && (
                  <p className="line-clamp-3 text-[11px] text-zinc-400">
                    {analysesByAssetId[inspectedAsset.id].summary}
                  </p>
                )}
                {transcriptsByAssetId[inspectedAsset.id]?.status && (
                  <Badge variant="muted">
                    Transcript: {transcriptsByAssetId[inspectedAsset.id].status}
                  </Badge>
                )}
              </>
            )
          )}
        </div>
      )}
    </div>
  );
}
