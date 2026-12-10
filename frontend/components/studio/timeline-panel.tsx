"use client";

import { useState } from "react";
import {
  Captions,
  Copy,
  Film,
  Redo2,
  Scissors,
  Trash2,
  Undo2,
  Volume2,
  VolumeX,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type { MusicAnalysisRead } from "@/types/auto-edit";
import type { MediaAsset } from "@/types/media";
import type { TranscriptionRead } from "@/types/transcription";
import { cn } from "@/lib/utils";

interface TimelinePanelProps {
  assetsById: Record<string, MediaAsset>;
  transcriptsByAssetId: Record<string, TranscriptionRead>;
  musicAnalysis?: MusicAnalysisRead | null;
  onOpenCaptionEditor: () => void;
}

export function TimelinePanel({
  assetsById,
  transcriptsByAssetId,
  musicAnalysis,
  onOpenCaptionEditor,
}: TimelinePanelProps) {
  const {
    planDoc,
    selectedItem,
    playheadSec,
    zoomPxPerSec,
    undoStack,
    redoStack,
    setSelectedItem,
    setPlayheadSec,
    setZoomPxPerSec,
    addAssetToTimeline,
    removeBackgroundMusic,
    reorderClip,
    trimClip,
    splitClipAtPlayhead,
    duplicateClip,
    deleteClip,
    updateClip,
    undo,
    redo,
    generateCaptionsFromTranscripts,
  } = useStudioStore();

  const [dragClipIdx, setDragClipIdx] = useState<number | null>(null);

  const totalDuration = Math.max(10, planDoc.estimated_duration_seconds || 0);
  const trackWidth = Math.max(700, Math.ceil((totalDuration + 4) * zoomPxPerSec));

  const selectedClip =
    selectedItem?.kind === "clip"
      ? planDoc.clips.find((c) => c.id === selectedItem.id) ?? null
      : null;

  function handleRulerClick(event: React.MouseEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const x = Math.max(0, event.clientX - rect.left);
    setPlayheadSec(Number((x / zoomPxPerSec).toFixed(2)));
  }

  return (
    <div className="flex h-full flex-col overflow-hidden border-b border-zinc-800 bg-[#0b0b0e]">
      {/* Timeline Action Bar */}
      <div className="flex h-9 shrink-0 items-center justify-between border-b border-zinc-800 bg-[#111114] px-3">
        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={undoStack.length === 0}
            onClick={undo}
            title="Undo (Ctrl+Z)"
            className="h-7 px-2 text-xs"
          >
            <Undo2 className="h-3.5 w-3.5" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={redoStack.length === 0}
            onClick={redo}
            title="Redo (Ctrl+Shift+Z)"
            className="h-7 px-2 text-xs"
          >
            <Redo2 className="h-3.5 w-3.5" />
          </Button>
          <span className="mx-1 text-zinc-800">|</span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={!selectedClip}
            onClick={() =>
              selectedClip && splitClipAtPlayhead(selectedClip.id, playheadSec)
            }
            title="Split at playhead (S)"
            className="h-7 px-2 text-xs"
          >
            <Scissors className="h-3.5 w-3.5" />
            Split
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={!selectedClip}
            onClick={() => selectedClip && duplicateClip(selectedClip.id)}
            title="Duplicate clip"
            className="h-7 px-2 text-xs"
          >
            <Copy className="h-3.5 w-3.5" />
            Duplicate
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={!selectedClip}
            onClick={() => selectedClip && deleteClip(selectedClip.id)}
            title="Delete selected (Del)"
            className="h-7 px-2 text-xs text-zinc-400 hover:text-red-400"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Delete
          </Button>
          <span className="mx-1 text-zinc-800">|</span>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              generateCaptionsFromTranscripts(transcriptsByAssetId, "auto");
              onOpenCaptionEditor();
            }}
            className="h-7 px-2.5 text-xs"
          >
            <Captions className="h-3.5 w-3.5" />
            Sync Captions
          </Button>
        </div>

        <div className="flex items-center gap-2 text-xs text-zinc-400">
          <span className="font-mono text-[11px] text-blue-400">
            {playheadSec.toFixed(1)}s /{" "}
            {planDoc.estimated_duration_seconds.toFixed(1)}s
          </span>
          <div className="flex items-center gap-0.5 rounded border border-zinc-800 bg-[#09090b] px-1">
            <button
              type="button"
              onClick={() => setZoomPxPerSec(zoomPxPerSec - 10)}
              className="rounded p-1 hover:text-zinc-100"
              title="Zoom out"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <span className="px-1 font-mono text-[10px] text-zinc-500">
              {zoomPxPerSec}px/s
            </span>
            <button
              type="button"
              onClick={() => setZoomPxPerSec(zoomPxPerSec + 10)}
              className="rounded p-1 hover:text-zinc-100"
              title="Zoom in"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Traditional Clip Inspector Bar (shown when a clip is selected) */}
      {selectedClip && (
        <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-zinc-800/80 bg-[#0d0d11] px-3 py-1.5 text-[11px] text-zinc-300">
          <span className="font-medium text-blue-400">
            Clip #{planDoc.clips.findIndex((c) => c.id === selectedClip.id) + 1}
          </span>

          <label className="flex items-center gap-1">
            <span className="text-zinc-500">In</span>
            <input
              type="number"
              step="0.1"
              min={0}
              max={Math.max(0, selectedClip.source_end_sec - 0.2)}
              value={Number(selectedClip.source_start_sec.toFixed(2))}
              onChange={(e) =>
                trimClip(
                  selectedClip.id,
                  Math.max(0, Number(e.target.value) || 0),
                  selectedClip.source_end_sec
                )
              }
              className="w-14 rounded border border-zinc-800 bg-[#09090b] px-1.5 py-0.5 text-zinc-100"
            />
          </label>

          <label className="flex items-center gap-1">
            <span className="text-zinc-500">Out</span>
            <input
              type="number"
              step="0.1"
              min={selectedClip.source_start_sec + 0.2}
              value={Number(selectedClip.source_end_sec.toFixed(2))}
              onChange={(e) =>
                trimClip(
                  selectedClip.id,
                  selectedClip.source_start_sec,
                  Math.max(
                    selectedClip.source_start_sec + 0.2,
                    Number(e.target.value) || selectedClip.source_end_sec
                  )
                )
              }
              className="w-14 rounded border border-zinc-800 bg-[#09090b] px-1.5 py-0.5 text-zinc-100"
            />
          </label>

          <label className="flex items-center gap-1">
            <span className="text-zinc-500">Speed</span>
            <select
              value={selectedClip.playback_speed}
              onChange={(e) =>
                updateClip(selectedClip.id, {
                  playback_speed: Number(e.target.value),
                })
              }
              className="rounded border border-zinc-800 bg-[#09090b] px-1.5 py-0.5 text-zinc-100"
            >
              {[0.5, 0.75, 1, 1.25, 1.5, 2].map((spd) => (
                <option key={spd} value={spd}>
                  {spd}x
                </option>
              ))}
            </select>
          </label>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() =>
                updateClip(selectedClip.id, { muted: !selectedClip.muted })
              }
              title={selectedClip.muted ? "Unmute clip" : "Mute clip"}
              className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
            >
              {selectedClip.muted ? (
                <VolumeX className="h-3.5 w-3.5 text-red-400" />
              ) : (
                <Volume2 className="h-3.5 w-3.5" />
              )}
            </button>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={selectedClip.muted ? 0 : selectedClip.volume}
              onChange={(e) =>
                updateClip(selectedClip.id, {
                  volume: Number(e.target.value),
                  muted: Number(e.target.value) === 0,
                })
              }
              className="w-16 accent-blue-500"
            />
          </div>

          <label className="flex items-center gap-1">
            <span className="text-zinc-500">Transition</span>
            <select
              value={selectedClip.transition?.type || "cut"}
              onChange={(e) => {
                const tType = e.target.value as
                  | "cut"
                  | "cross_dissolve"
                  | "fade_through_black"
                  | "wipe_left"
                  | "slide_left"
                  | "zoom_transition"
                  | "whip_pan"
                  | "blur_transition"
                  | "glitch"
                  | "flash_white"
                  | "flash_black";
                updateClip(selectedClip.id, {
                  transition: {
                    type: tType,
                    duration_seconds: tType === "cut" ? 0 : 0.4,
                    transition_alignment: "center",
                    enabled: tType !== "cut",
                  },
                });
              }}
              className="rounded border border-zinc-800 bg-[#09090b] px-1.5 py-0.5 text-zinc-100"
            >
              <option value="cut">Cut</option>
              <option value="cross_dissolve">Cross Dissolve</option>
              <option value="fade_through_black">Fade Black</option>
              <option value="wipe_left">Wipe Left</option>
              <option value="slide_left">Slide Left</option>
              <option value="zoom_transition">Zoom Transition</option>
              <option value="whip_pan">Whip Pan</option>
              <option value="blur_transition">Blur Transition</option>
              <option value="glitch">Glitch Pixelize</option>
              <option value="flash_white">Flash White</option>
              <option value="flash_black">Flash Black</option>
            </select>
          </label>

          <label className="flex items-center gap-1">
            <span className="text-zinc-500">Fit</span>
            <select
              value={selectedClip.fit_mode || "cover"}
              onChange={(e) =>
                updateClip(selectedClip.id, {
                  fit_mode: e.target.value as "cover" | "contain",
                })
              }
              className="rounded border border-zinc-800 bg-[#09090b] px-1.5 py-0.5 text-zinc-100"
            >
              <option value="cover">Cover (Fill)</option>
              <option value="contain">Contain (Fit)</option>
            </select>
          </label>
        </div>
      )}

      {/* Scrollable Multi-Track Canvas */}
      <div className="flex flex-1 overflow-auto min-h-0">
        {/* Track Labels */}
        <div className="sticky left-0 z-20 flex w-14 shrink-0 flex-col border-r border-zinc-800 bg-[#111114] text-[10px] font-semibold text-zinc-500">
          <div className="flex h-8 items-center border-b border-zinc-800 px-2">
            Time
          </div>
          <div className="flex h-12 items-center border-b border-zinc-800/70 px-2 text-amber-400">
            CC
          </div>
          <div className="flex h-[72px] items-center border-b border-zinc-800/70 px-2 text-blue-400">
            V1
          </div>
          <div className="flex h-11 items-center border-b border-zinc-800/70 px-2">
            V2
          </div>
          <div className="flex h-11 items-center border-b border-zinc-800/70 px-2">
            A1
          </div>
          <div className="flex h-11 items-center px-2 text-emerald-400">
            A2
          </div>
        </div>

        {/* Timeline Tracks Area */}
        <div
          className="relative select-none"
          style={{ width: `${trackWidth}px` }}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            const assetId = e.dataTransfer.getData(
              "application/x-clipgemini-asset-id"
            );
            if (assetId && assetsById[assetId]) {
              addAssetToTimeline(assetsById[assetId]);
            }
          }}
        >
          {/* Ruler (32px) */}
          <div
            onClick={handleRulerClick}
            className="relative h-8 cursor-pointer border-b border-zinc-800 bg-[#0e0e13]"
          >
            {Array.from({ length: Math.ceil(totalDuration) + 2 }).map(
              (_, sec) => (
                <div
                  key={sec}
                  style={{ left: `${sec * zoomPxPerSec}px` }}
                  className="absolute top-0 bottom-0 border-l border-zinc-800/90 pl-1 pt-1 font-mono text-[10px] text-zinc-500"
                >
                  {sec}s
                </div>
              )
            )}
            {/* Beat Markers on Ruler */}
            {planDoc.beat_sync?.enabled &&
              planDoc.beat_sync.beat_timestamps
                .filter((bt) => bt <= totalDuration + 1)
                .map((bt, idx) => (
                  <div
                    key={`beat-${idx}`}
                    style={{ left: `${bt * zoomPxPerSec}px` }}
                    title={`Beat at ${bt.toFixed(2)}s`}
                    className="pointer-events-none absolute top-0 bottom-0 w-px bg-amber-400/55"
                  />
                ))}
          </div>

          {/* CC Track (48px) */}
          <div className="relative h-12 border-b border-zinc-800/70 bg-[#0a0a0d]">
            {planDoc.captions.map((cap) => {
              const left = cap.start_time * zoomPxPerSec;
              const width = Math.max(
                36,
                (cap.end_time - cap.start_time) * zoomPxPerSec
              );
              const isSel =
                selectedItem?.kind === "caption" &&
                selectedItem.id === cap.caption_id;
              return (
                <button
                  key={cap.caption_id}
                  type="button"
                  onClick={() => {
                    setSelectedItem({ kind: "caption", id: cap.caption_id });
                    setPlayheadSec(cap.start_time);
                    onOpenCaptionEditor();
                  }}
                  style={{ left: `${left}px`, width: `${width}px` }}
                  className={cn(
                    "absolute top-2 flex h-8 items-center truncate rounded border px-2 text-left text-[11px] transition-colors",
                    isSel
                      ? "border-amber-400 bg-amber-500/25 text-amber-100"
                      : "border-zinc-700 bg-zinc-800/90 text-zinc-200 hover:border-zinc-500"
                  )}
                >
                  {cap.text}
                </button>
              );
            })}
          </div>

          {/* V1 Primary Video Track (72px) */}
          <div className="relative h-[72px] border-b border-zinc-800/70 bg-[#0d0d11]">
            {planDoc.clips.length === 0 && (
              <div className="flex h-full items-center px-4 text-xs text-zinc-600">
                Drag clips from Media Library or click + to build your timeline
              </div>
            )}
            {planDoc.clips.map((clip, idx) => {
              const left = clip.timeline_start_sec * zoomPxPerSec;
              const width = Math.max(
                52,
                clip.clip_duration_seconds * zoomPxPerSec
              );
              const isSel =
                selectedItem?.kind === "clip" && selectedItem.id === clip.id;
              const asset = assetsById[clip.asset_id];

              return (
                <div
                  key={clip.id}
                  draggable
                  onDragStart={() => setDragClipIdx(idx)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.stopPropagation();
                    if (dragClipIdx !== null && dragClipIdx !== idx) {
                      reorderClip(dragClipIdx, idx);
                    }
                    setDragClipIdx(null);
                  }}
                  onClick={() => {
                    setSelectedItem({ kind: "clip", id: clip.id });
                    setPlayheadSec(clip.timeline_start_sec);
                  }}
                  style={{ left: `${left}px`, width: `${width}px` }}
                  className={cn(
                    "group absolute top-1.5 flex h-[60px] cursor-pointer overflow-hidden rounded border transition-colors",
                    !clip.enabled && "opacity-40",
                    isSel
                      ? "border-blue-400 ring-1 ring-blue-400/60"
                      : "border-zinc-700 hover:border-zinc-500"
                  )}
                >
                  {/* Thumbnail backdrop */}
                  <div className="relative h-full w-full bg-zinc-900">
                    {asset?.has_thumbnail ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={apiClient.getAssetThumbnailUrl(asset.id)}
                        alt={clip.original_filename}
                        className="h-full w-full object-cover opacity-45"
                      />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center text-zinc-700">
                        <Film className="h-4 w-4" />
                      </div>
                    )}

                    {/* Left & Right trim handle indicators on selection */}
                    {isSel && (
                      <>
                        <div className="absolute top-0 bottom-0 left-0 w-1.5 bg-blue-400" />
                        <div className="absolute top-0 right-0 bottom-0 w-1.5 bg-blue-400" />
                      </>
                    )}

                    <div className="absolute inset-0 flex flex-col justify-between bg-gradient-to-t from-black/80 via-black/20 to-black/60 px-2 py-1">
                      <span className="truncate text-[11px] font-medium text-zinc-100">
                        #{idx + 1} {clip.original_filename}
                      </span>
                      <span className="font-mono text-[10px] text-zinc-300">
                        {clip.clip_duration_seconds.toFixed(1)}s ·{" "}
                        {clip.playback_speed}x
                      </span>
                    </div>
                  </div>
                  {clip.transition &&
                    clip.transition.enabled &&
                    clip.transition.type !== "cut" && (
                      <span className="pointer-events-none absolute right-1 bottom-1 rounded bg-blue-600/80 px-1.5 py-0.5 text-[9px] font-medium text-white">
                        {clip.transition.type === "cross_dissolve"
                          ? "Dissolve"
                          : clip.transition.type === "fade_through_black"
                          ? "Black"
                          : clip.transition.type === "wipe_left"
                          ? "Wipe"
                          : clip.transition.type === "slide_left"
                          ? "Slide L"
                          : clip.transition.type === "slide_right"
                          ? "Slide R"
                          : clip.transition.type === "circle_open"
                          ? "Circle"
                          : clip.transition.type === "flash_white"
                          ? "Flash W"
                          : clip.transition.type === "flash_black"
                          ? "Flash B"
                          : "Radial"}
                      </span>
                    )}
                </div>
              );
            })}
          </div>

          {/* V2 Overlay Track (44px) */}
          <div className="relative h-11 border-b border-zinc-800/70 bg-[#0a0a0d]">
            {planDoc.overlay_clips.map((ov) => (
              <div
                key={ov.id}
                style={{
                  left: `${ov.timeline_start_sec * zoomPxPerSec}px`,
                  width: `${Math.max(36, ov.clip_duration_seconds * zoomPxPerSec)}px`,
                }}
                className="absolute top-1.5 h-8 truncate rounded border border-purple-700 bg-purple-900/40 px-2 text-[10px] leading-8 text-purple-200"
              >
                {ov.original_filename}
              </div>
            ))}
          </div>

          {/* A1 Background Audio / Soundtrack & SFX Track (44px) */}
          <div className="relative h-11 border-b border-zinc-800/70 bg-[#0a0a0d]">
            {planDoc.background_music?.asset_id && (
              <div
                style={{
                  left: "0px",
                  width: `${Math.max(80, totalDuration * zoomPxPerSec)}px`,
                }}
                className="absolute top-1.5 flex h-8 items-center justify-between overflow-hidden rounded border border-purple-700/70 bg-purple-950/40 px-2 text-[10px] text-purple-200"
              >
                {musicAnalysis && musicAnalysis.waveform_peaks.length > 0 && (
                  <div className="pointer-events-none absolute inset-0 flex items-end gap-[2px] px-1 opacity-35">
                    {musicAnalysis.waveform_peaks.map((pk, idx) => (
                      <div
                        key={idx}
                        style={{ height: `${Math.max(12, Math.round(pk * 100))}%` }}
                        className="flex-1 bg-purple-400"
                      />
                    ))}
                  </div>
                )}
                <span className="relative z-10 truncate font-medium">
                  ♪ {assetsById[planDoc.background_music.asset_id]?.original_filename ?? "Soundtrack"}
                </span>
                <span className="relative z-10 flex items-center gap-1.5 shrink-0 font-mono text-[9px] text-purple-300">
                  {Math.round(planDoc.background_music.volume * 100)}%
                  {planDoc.beat_sync?.bpm ? ` · ${Math.round(planDoc.beat_sync.bpm)} BPM` : ""}
                  <button
                    type="button"
                    onClick={removeBackgroundMusic}
                    title="Remove background music"
                    className="rounded px-1 text-purple-300 hover:bg-purple-800/60 hover:text-white"
                  >
                    ×
                  </button>
                </span>
              </div>
            )}

            {/* AI-generated SFX Markers on A1 */}
            {(planDoc.sfx_events ?? []).map((ev, idx) => (
              <button
                key={`sfx-${idx}`}
                type="button"
                onClick={() => setPlayheadSec(ev.time_sec)}
                style={{ left: `${ev.time_sec * zoomPxPerSec}px` }}
                title={`${ev.label || ev.sfx_type} at ${ev.time_sec.toFixed(2)}s`}
                className="absolute bottom-0.5 z-20 rounded-full border border-cyan-500/60 bg-cyan-950/90 px-1.5 py-0 text-[9px] font-medium text-cyan-200 hover:border-cyan-400"
              >
                ⚡ {ev.sfx_type}
              </button>
            ))}
          </div>

          {/* A2 Source Audio Track (44px) */}
          <div className="relative h-11 bg-[#0a0a0d]">
            {planDoc.clips
              .filter((c) => !c.muted && c.enabled && c.item_type !== "image")
              .map((clip) => (
                <div
                  key={`aud-${clip.id}`}
                  style={{
                    left: `${clip.timeline_start_sec * zoomPxPerSec}px`,
                    width: `${Math.max(36, clip.clip_duration_seconds * zoomPxPerSec)}px`,
                  }}
                  className="absolute top-1.5 h-8 truncate rounded border border-emerald-800/70 bg-emerald-950/50 px-2 text-[10px] leading-8 text-emerald-300"
                >
                  Audio · {Math.round(clip.volume * 100)}%
                </div>
              ))}
          </div>

          {/* Playhead Line */}
          <div
            style={{ left: `${playheadSec * zoomPxPerSec}px` }}
            className="pointer-events-none absolute top-0 bottom-0 z-30 w-0.5 bg-red-500"
          >
            <div className="-ml-1.5 h-2.5 w-3.5 rounded-b bg-red-500" />
          </div>
        </div>
      </div>
    </div>
  );
}
