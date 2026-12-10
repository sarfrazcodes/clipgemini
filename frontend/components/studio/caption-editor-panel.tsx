"use client";

import { useState } from "react";
import { Captions, Merge, Plus, Scissors, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useStudioStore } from "@/stores/studio-store";
import type { CaptionPresetId } from "@/types/editing-plan";
import type { TranscriptionRead } from "@/types/transcription";

const STYLE_PRESETS: { id: CaptionPresetId; label: string }[] = [
  { id: "classic", label: "Classic" },
  { id: "bold", label: "Bold" },
  { id: "karaoke", label: "Karaoke" },
  { id: "minimal", label: "Minimal" },
  { id: "pop", label: "Pop" },
];

interface CaptionEditorPanelProps {
  transcriptsByAssetId: Record<string, TranscriptionRead>;
  onClose: () => void;
}

export function CaptionEditorPanel({
  transcriptsByAssetId,
  onClose,
}: CaptionEditorPanelProps) {
  const {
    planDoc,
    selectedItem,
    playheadSec,
    setSelectedItem,
    addCaption,
    updateCaption,
    splitCaption,
    mergeCaptionWithNext,
    deleteCaption,
    setCaptionPresetAll,
    generateCaptionsFromTranscripts,
  } = useStudioStore();

  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  const selectedCaption =
    selectedItem?.kind === "caption"
      ? planDoc.captions.find((c) => c.caption_id === selectedItem.id) ?? null
      : null;

  const hasCompletedTranscript = planDoc.clips.some(
    (c) =>
      c.item_type === "video" &&
      transcriptsByAssetId[c.asset_id]?.status === "completed"
  );

  function handleSyncTranscripts(mode: "roman" | "original") {
    const res = generateCaptionsFromTranscripts(transcriptsByAssetId, mode);
    if (res.generatedCount === 0) {
      setSyncNotice(
        "No completed speech transcriptions found for timeline clips. Transcribe source footage first."
      );
    } else {
      setSyncNotice(`Synced ${res.generatedCount} real spoken caption cue(s).`);
    }
  }

  return (
    <div className="flex h-64 shrink-0 flex-col border-t border-zinc-800 bg-[#111114]">
      <div className="flex h-9 items-center justify-between border-b border-zinc-800 px-3">
        <div className="flex items-center gap-2 text-xs font-semibold text-zinc-200">
          <Captions className="h-3.5 w-3.5 text-amber-400" />
          Caption Editor ({planDoc.captions.length})
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => handleSyncTranscripts("roman")}
            className="rounded border border-zinc-700 px-2 py-0.5 text-[11px] text-zinc-300 hover:bg-zinc-800"
          >
            Use Roman Hindi
          </button>
          <button
            type="button"
            onClick={() => handleSyncTranscripts("original")}
            className="rounded border border-zinc-700 px-2 py-0.5 text-[11px] text-zinc-300 hover:bg-zinc-800"
          >
            Use Original Script
          </button>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            onClick={() =>
              addCaption({
                caption_id: `cap_${Date.now()}`,
                text: "New caption",
                start_time: Number(playheadSec.toFixed(2)),
                end_time: Number((playheadSec + 2).toFixed(2)),
                style_id: planDoc.subtitles.style_id || "classic",
                position: "bottom",
                font_size: 48,
                text_color: "#FFFFFF",
                highlight_color: "#FACC15",
                background_opacity: 0.65,
                outline: true,
                alignment: "center",
                enabled: true,
                manually_edited: true,
              })
            }
            className="h-6 px-2 text-[11px]"
          >
            <Plus className="h-3 w-3" />
            Add
          </Button>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-zinc-400 hover:bg-zinc-800"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {(syncNotice || (planDoc.clips.some((c) => c.item_type === "video") && !hasCompletedTranscript)) && (
        <div className="border-b border-amber-800/40 bg-amber-950/30 px-3 py-1.5 text-[11px] text-amber-200">
          {syncNotice ||
            "No completed speech transcriptions found for active video clips. Transcribe source videos on the left panel before syncing speech captions."}
        </div>
      )}

      <div className="flex flex-1 overflow-hidden">
        {/* Caption List */}
        <div className="w-1/2 space-y-1 overflow-y-auto border-r border-zinc-800 p-2">
          {planDoc.captions.length === 0 ? (
            <p className="p-3 text-xs text-zinc-500">
              No captions yet. Click Sync Captions or Add.
            </p>
          ) : (
            planDoc.captions.map((cap) => (
              <button
                key={cap.caption_id}
                type="button"
                onClick={() =>
                  setSelectedItem({ kind: "caption", id: cap.caption_id })
                }
                className={`flex w-full items-center justify-between gap-2 rounded border px-2.5 py-1.5 text-left text-xs ${
                  selectedCaption?.caption_id === cap.caption_id
                    ? "border-amber-500/70 bg-amber-950/30 text-zinc-100"
                    : "border-zinc-800 bg-[#09090b] text-zinc-300"
                }`}
              >
                <span className="truncate">{cap.text}</span>
                <span className="shrink-0 font-mono text-[10px] text-zinc-500">
                  {cap.start_time.toFixed(1)}s–{cap.end_time.toFixed(1)}s
                </span>
              </button>
            ))
          )}
        </div>

        {/* Selected Caption Form */}
        <div className="flex-1 space-y-2.5 overflow-y-auto p-3 text-xs">
          <div className="flex flex-wrap items-center gap-1">
            {STYLE_PRESETS.map((st) => (
              <button
                key={st.id}
                type="button"
                onClick={() => setCaptionPresetAll(st.id)}
                className={`rounded border px-2 py-0.5 text-[11px] ${
                  (selectedCaption?.style_id ?? planDoc.subtitles.style_id) ===
                  st.id
                    ? "border-blue-500 bg-blue-600/20 text-blue-300"
                    : "border-zinc-800 bg-[#09090b] text-zinc-400"
                }`}
              >
                {st.label}
              </button>
            ))}
          </div>

          {selectedCaption ? (
            <>
              <textarea
                rows={2}
                value={selectedCaption.text}
                onChange={(e) =>
                  updateCaption(selectedCaption.caption_id, {
                    text: e.target.value,
                  })
                }
                className="w-full resize-none rounded border border-zinc-800 bg-[#09090b] px-2.5 py-1.5 text-xs text-zinc-100"
              />

              <div className="grid grid-cols-4 gap-2">
                <label className="space-y-0.5">
                  <span className="text-[10px] text-zinc-500">Start</span>
                  <input
                    type="number"
                    step="0.1"
                    min={0}
                    value={selectedCaption.start_time}
                    onChange={(e) =>
                      updateCaption(selectedCaption.caption_id, {
                        start_time: Math.max(0, Number(e.target.value)),
                      })
                    }
                    className="w-full rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-xs"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] text-zinc-500">End</span>
                  <input
                    type="number"
                    step="0.1"
                    min={selectedCaption.start_time + 0.1}
                    value={selectedCaption.end_time}
                    onChange={(e) =>
                      updateCaption(selectedCaption.caption_id, {
                        end_time: Math.max(
                          selectedCaption.start_time + 0.1,
                          Number(e.target.value)
                        ),
                      })
                    }
                    className="w-full rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-xs"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] text-zinc-500">Size</span>
                  <input
                    type="number"
                    min={18}
                    max={120}
                    value={selectedCaption.font_size}
                    onChange={(e) =>
                      updateCaption(selectedCaption.caption_id, {
                        font_size: Number(e.target.value),
                      })
                    }
                    className="w-full rounded border border-zinc-800 bg-[#09090b] px-2 py-1 text-xs"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] text-zinc-500">Preset</span>
                  <select
                    value={selectedCaption.position}
                    onChange={(e) => {
                      const pos = e.target.value as "bottom" | "center" | "top";
                      const defaultY = pos === "top" ? 12 : pos === "center" ? 50 : 88;
                      updateCaption(selectedCaption.caption_id, {
                        position: pos,
                        position_x: 50,
                        position_y: defaultY,
                      });
                    }}
                    className="w-full rounded border border-zinc-800 bg-[#09090b] px-1.5 py-1 text-xs"
                  >
                    <option value="bottom">Bottom</option>
                    <option value="center">Center</option>
                    <option value="top">Top</option>
                  </select>
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3 rounded-lg border border-zinc-800/80 bg-[#09090b] px-2.5 py-2">
                <label className="space-y-1">
                  <div className="flex items-center justify-between text-[10px] text-zinc-400">
                    <span>Horizontal (X)</span>
                    <span className="font-mono">
                      {Math.round(selectedCaption.position_x ?? 50)}%
                    </span>
                  </div>
                  <input
                    type="range"
                    min={5}
                    max={95}
                    step={1}
                    value={selectedCaption.position_x ?? 50}
                    onChange={(e) =>
                      updateCaption(selectedCaption.caption_id, {
                        position_x: Number(e.target.value),
                      })
                    }
                    className="w-full accent-blue-500"
                  />
                </label>
                <label className="space-y-1">
                  <div className="flex items-center justify-between text-[10px] text-zinc-400">
                    <span>Vertical (Y)</span>
                    <span className="font-mono">
                      {Math.round(
                        selectedCaption.position_y ??
                          (selectedCaption.position === "top"
                            ? 12
                            : selectedCaption.position === "center"
                            ? 50
                            : 88)
                      )}
                      %
                    </span>
                  </div>
                  <input
                    type="range"
                    min={5}
                    max={95}
                    step={1}
                    value={
                      selectedCaption.position_y ??
                      (selectedCaption.position === "top"
                        ? 12
                        : selectedCaption.position === "center"
                        ? 50
                        : 88)
                    }
                    onChange={(e) =>
                      updateCaption(selectedCaption.caption_id, {
                        position_y: Number(e.target.value),
                      })
                    }
                    className="w-full accent-blue-500"
                  />
                </label>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => splitCaption(selectedCaption.caption_id)}
                  className="h-6 px-2 text-[11px]"
                >
                  <Scissors className="h-3 w-3" />
                  Split
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    mergeCaptionWithNext(selectedCaption.caption_id)
                  }
                  className="h-6 px-2 text-[11px]"
                >
                  <Merge className="h-3 w-3" />
                  Merge Next
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => deleteCaption(selectedCaption.caption_id)}
                  className="h-6 px-2 text-[11px] text-red-400"
                >
                  <Trash2 className="h-3 w-3" />
                  Delete
                </Button>
              </div>
            </>
          ) : (
            <p className="text-zinc-500">
              Select a caption on the left or CC track to edit text and timing.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
