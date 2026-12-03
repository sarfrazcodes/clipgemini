"use client";

import { useMemo, useState } from "react";
import { AlertCircle, Clapperboard, Loader2, Sparkles, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { MediaAsset } from "@/types/media";
import type { ViralReelResponse } from "@/types/viral-reel";

interface ViralReelModalProps {
  projectId: string;
  assets: MediaAsset[];
  onCompleted: (res: ViralReelResponse) => void;
  onClose: () => void;
}

export function ViralReelModal({
  projectId,
  assets,
  onCompleted,
  onClose,
}: ViralReelModalProps) {
  const audioAssets = useMemo(
    () => assets.filter((a) => a.content_type.startsWith("audio/")),
    [assets]
  );

  const [prompt, setPrompt] = useState(
    "Start with the uploaded dialogue. Keep music low initially, build up to a dramatic beat drop, then cut fast through images and clips with flash transitions and cinematic zoom effects."
  );
  const [template, setTemplate] = useState<
    "auto" | "dialogue_first" | "music_buildup" | "pure_music" | "cinematic_story"
  >("auto");
  const [aspectRatio, setAspectRatio] = useState<"9:16" | "16:9" | "1:1">("9:16");
  const [duration, setDuration] = useState("30");
  const [dialogueId, setDialogueId] = useState(
    () =>
      audioAssets.find((a) =>
        ["dialogue", "narration"].includes(a.asset_role || "")
      )?.id ?? ""
  );
  const [soundtrackId, setSoundtrackId] = useState(
    () => audioAssets.find((a) => a.asset_role === "soundtrack")?.id ?? ""
  );
  const [manualDropSec, setManualDropSec] = useState("");
  const [transitionIntensity, setTransitionIntensity] = useState<
    "subtle" | "balanced" | "dramatic"
  >("dramatic");
  const [beatSyncStrength, setBeatSyncStrength] = useState<
    "loose" | "balanced" | "strict"
  >("balanced");
  const [captionStyle, setCaptionStyle] = useState<
    "off" | "classic" | "bold" | "karaoke" | "minimal" | "pop"
  >("bold");
  const [captionScript, setCaptionScript] = useState<"auto" | "original" | "roman">(
    "roman"
  );
  const [reducedFlashing, setReducedFlashing] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(autoRender: boolean) {
    setRunning(true);
    setError(null);
    try {
      const res = await apiClient.runViralReel(projectId, {
        prompt: prompt.trim(),
        aspect_ratio: aspectRatio,
        target_duration_seconds: Math.max(5, Math.min(300, Number(duration) || 30)),
        editing_style: "cinematic",
        narrative_template: template,
        dialogue_asset_id: dialogueId || null,
        soundtrack_asset_id: soundtrackId || null,
        manual_drop_sec: manualDropSec.trim() ? Number(manualDropSec) : null,
        transition_intensity: transitionIntensity,
        beat_sync_enabled: true,
        beat_sync_strength: beatSyncStrength,
        reduced_flashing: reducedFlashing,
        caption_style: captionStyle,
        caption_script: captionScript,
        dialogue_volume: 1.0,
        background_music_volume: 0.65,
        original_audio_volume: 1.0,
        mute_original_audio: false,
        duck_music_under_dialogue: true,
        auto_render: autoRender,
      });
      onCompleted(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Viral Reel generation failed."
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-[#0d0d10] shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-500/15 text-blue-400">
              <Clapperboard className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">
                Viral Reel Director
              </h2>
              <p className="text-[11px] text-zinc-400">
                Dialogue-first pacing, music build-up & beat-drop sync, flash transitions, Roman Hindi captions
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1">
              <span className="text-zinc-400">Narrative Structure</span>
              <select
                value={template}
                onChange={(e) => setTemplate(e.target.value as typeof template)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="auto">AI Auto Select</option>
                <option value="dialogue_first">Dialogue First -&gt; Drop</option>
                <option value="music_buildup">Music Build-Up</option>
                <option value="pure_music">Pure Music Beat Edit</option>
                <option value="cinematic_story">Cinematic Story</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Aspect Ratio</span>
              <select
                value={aspectRatio}
                onChange={(e) => setAspectRatio(e.target.value as typeof aspectRatio)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="9:16">9:16 Reels / Shorts</option>
                <option value="16:9">16:9 Landscape</option>
                <option value="1:1">1:1 Square</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Target Duration (sec)</span>
              <input
                type="number"
                min={5}
                max={300}
                value={duration}
                onChange={(e) => setDuration(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              />
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1">
              <span className="text-zinc-400">Dialogue / Narration</span>
              <select
                value={dialogueId}
                onChange={(e) => setDialogueId(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="">Auto / None</option>
                {audioAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.original_filename}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Background Soundtrack</span>
              <select
                value={soundtrackId}
                onChange={(e) => setSoundtrackId(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="">No music</option>
                {audioAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.original_filename}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Manual Beat Drop (sec, opt.)</span>
              <input
                type="number"
                step="0.1"
                min={0}
                value={manualDropSec}
                onChange={(e) => setManualDropSec(e.target.value)}
                placeholder="Auto-detect"
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              />
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-4">
            <label className="space-y-1">
              <span className="text-zinc-400">Transitions</span>
              <select
                value={transitionIntensity}
                onChange={(e) =>
                  setTransitionIntensity(e.target.value as typeof transitionIntensity)
                }
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="subtle">Subtle</option>
                <option value="balanced">Balanced</option>
                <option value="dramatic">Dramatic</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Beat Sync</span>
              <select
                value={beatSyncStrength}
                onChange={(e) =>
                  setBeatSyncStrength(e.target.value as typeof beatSyncStrength)
                }
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="loose">Loose</option>
                <option value="balanced">Balanced</option>
                <option value="strict">Strict</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Caption Style</span>
              <select
                value={captionStyle}
                onChange={(e) => setCaptionStyle(e.target.value as typeof captionStyle)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="off">Off</option>
                <option value="classic">Classic</option>
                <option value="bold">Bold</option>
                <option value="karaoke">Karaoke</option>
                <option value="minimal">Minimal</option>
                <option value="pop">Pop</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Caption Script</span>
              <select
                value={captionScript}
                onChange={(e) => setCaptionScript(e.target.value as typeof captionScript)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="roman">Roman Hindi</option>
                <option value="original">Original Script</option>
                <option value="auto">Auto</option>
              </select>
            </label>
          </div>

          <label className="flex items-center gap-2 text-zinc-300">
            <input
              type="checkbox"
              checked={reducedFlashing}
              onChange={(e) => setReducedFlashing(e.target.checked)}
            />
            Reduced flashing mode (softens flash_white / flash_black to cross dissolves)
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-400">Creative Instructions</span>
            <textarea
              rows={3}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="w-full resize-none rounded-xl border border-zinc-800 bg-[#09090b] p-3 text-zinc-100"
            />
          </label>

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-red-900/60 bg-red-950/40 px-3 py-2 text-red-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2.5 border-t border-zinc-800 px-5 py-3.5">
          <Button type="button" variant="ghost" onClick={onClose} disabled={running}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={running}
            onClick={() => void handleSubmit(false)}
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            Generate Reel Plan
          </Button>
          <Button
            type="button"
            disabled={running}
            onClick={() => void handleSubmit(true)}
            className="bg-blue-600 text-white hover:bg-blue-500"
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Clapperboard className="h-3.5 w-3.5" />}
            Generate & Render Reel MP4
          </Button>
        </div>
      </div>
    </div>
  );
}
