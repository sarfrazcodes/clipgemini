"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertCircle,
  Check,
  Loader2,
  Music,
  Sparkles,
  Wand2,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { VideoAnalysis } from "@/types/analysis";
import type {
  AutoEditResponse,
  MusicAnalysisRead,
} from "@/types/auto-edit";
import type { MediaAsset } from "@/types/media";

interface AutoEditModalProps {
  projectId: string;
  assets: MediaAsset[];
  analysesByAssetId: Record<string, VideoAnalysis | null>;
  onAnalyzeAsset: (assetId: string) => Promise<void>;
  onCompleted: (
    result: AutoEditResponse,
    musicAnalysis: MusicAnalysisRead | null
  ) => void;
  onClose: () => void;
}

const DURATION_PRESETS = [15, 30, 45, 60];
const EDITING_STYLES = [
  { id: "viral", label: "Viral Social" },
  { id: "cinematic", label: "Cinematic" },
  { id: "energetic", label: "Energetic" },
  { id: "travel", label: "Travel Montage" },
  { id: "documentary", label: "Documentary" },
  { id: "storytelling", label: "Storytelling" },
  { id: "promotional", label: "Promotional" },
  { id: "music_video", label: "Music Video" },
];

export function AutoEditModal({
  projectId,
  assets,
  analysesByAssetId,
  onAnalyzeAsset,
  onCompleted,
  onClose,
}: AutoEditModalProps) {
  const visualAssets = useMemo(
    () =>
      assets.filter(
        (a) =>
          a.content_type.startsWith("video/") ||
          a.content_type.startsWith("image/")
      ),
    [assets]
  );
  const audioAssets = useMemo(
    () =>
      assets.filter(
        (a) =>
          a.content_type.startsWith("audio/") ||
          (a.content_type.startsWith("video/") && Boolean(a.audio_codec))
      ),
    [assets]
  );

  const [selectedVideoIds, setSelectedVideoIds] = useState<string[]>(() =>
    visualAssets.map((a) => a.id)
  );
  const [soundtrackId, setSoundtrackId] = useState<string>(() => {
    const pureAudio = assets.find((a) => a.content_type.startsWith("audio/"));
    return pureAudio?.id ?? "";
  });
  const [musicAnalysis, setMusicAnalysis] = useState<MusicAnalysisRead | null>(
    null
  );
  const [analyzingMusic, setAnalyzingMusic] = useState(false);

  const [durationPreset, setDurationPreset] = useState<number>(30);
  const [customDuration, setCustomDuration] = useState<string>("30");
  const [aspectRatio, setAspectRatio] = useState<"9:16" | "16:9" | "1:1">("9:16");
  const [editingStyle, setEditingStyle] = useState<string>("viral");
  const [transitionIntensity, setTransitionIntensity] = useState<
    "minimal" | "balanced" | "dynamic"
  >("balanced");

  const [beatSyncEnabled, setBeatSyncEnabled] = useState(true);
  const [beatSyncStrength, setBeatSyncStrength] = useState<
    "loose" | "balanced" | "strict"
  >("balanced");

  const [bgVolume, setBgVolume] = useState(0.35);
  const [origVolume, setOrigVolume] = useState(1.0);
  const [muteOrig, setMuteOrig] = useState(false);
  const [preserveSpeech, setPreserveSpeech] = useState(true);
  const [duckUnderSpeech, setDuckUnderSpeech] = useState(true);

  const [captionStyle, setCaptionStyle] = useState<
    "off" | "classic" | "bold" | "karaoke" | "minimal" | "pop"
  >("bold");
  const [prompt, setPrompt] = useState(
    "Create an engaging reel using the strongest visual moments, synchronize cuts with the music, use smooth transitions, and end memorably."
  );

  const [running, setRunning] = useState(false);
  const [analyzingMissing, setAnalyzingMissing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!soundtrackId) return;
    let cancelled = false;
    apiClient
      .getMusicAnalysis(soundtrackId)
      .then((res) => {
        if (!cancelled) setMusicAnalysis(res);
      })
      .catch(() => {
        if (!cancelled) setMusicAnalysis(null);
      });
    return () => {
      cancelled = true;
    };
  }, [soundtrackId]);

  const activeMusicAnalysis = soundtrackId ? musicAnalysis : null;

  const unanalyzedSelectedVideos = selectedVideoIds.filter((id) => {
    const asset = visualAssets.find((a) => a.id === id);
    if (!asset || asset.content_type.startsWith("image/")) return false;
    return analysesByAssetId[id]?.status !== "completed";
  });

  async function handleAnalyzeBeats() {
    if (!soundtrackId) return;
    setAnalyzingMusic(true);
    setError(null);
    try {
      const res = await apiClient.analyzeMusic(soundtrackId);
      setMusicAnalysis(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to analyze soundtrack."
      );
    } finally {
      setAnalyzingMusic(false);
    }
  }

  async function handleAnalyzeMissingVideos() {
    setAnalyzingMissing(true);
    setError(null);
    try {
      for (const vid of unanalyzedSelectedVideos) {
        await onAnalyzeAsset(vid);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to analyze selected videos."
      );
    } finally {
      setAnalyzingMissing(false);
    }
  }

  async function handleSubmit(autoRender: boolean) {
    if (selectedVideoIds.length === 0) {
      setError("Select at least one source video or image.");
      return;
    }
    if (unanalyzedSelectedVideos.length > 0) {
      setError(
        "Complete AI Video Analysis for all selected videos first (click Analyze Missing Videos)."
      );
      return;
    }

    const targetDur = Math.max(
      3,
      Math.min(600, Number(customDuration) || durationPreset)
    );

    setRunning(true);
    setError(null);
    try {
      let latestMusic = musicAnalysis;
      if (soundtrackId && !latestMusic) {
        latestMusic = await apiClient.analyzeMusic(soundtrackId);
        setMusicAnalysis(latestMusic);
      }

      const res = await apiClient.runAutoEdit(projectId, {
        prompt: prompt.trim(),
        video_asset_ids: selectedVideoIds,
        soundtrack_asset_id: soundtrackId || null,
        target_duration_seconds: targetDur,
        aspect_ratio: aspectRatio,
        editing_style: editingStyle,
        transition_intensity: transitionIntensity,
        beat_sync_enabled: beatSyncEnabled,
        beat_sync_strength: beatSyncStrength,
        caption_style: captionStyle,
        caption_script: "auto",
        audio: {
          background_music_volume: bgVolume,
          original_audio_volume: origVolume,
          mute_original_audio: muteOrig,
          preserve_speech: preserveSpeech,
          duck_under_speech: duckUnderSpeech,
          fade_in_seconds: 0.5,
          fade_out_seconds: 1.0,
          start_offset_seconds: 0.0,
          loop_to_fit: false,
        },
        auto_render: autoRender,
      });

      onCompleted(res, latestMusic);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "AI Auto Edit generation failed."
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-[#0d0d10] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-500/15 text-blue-400">
              <Wand2 className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">
                AI Auto Edit Director
              </h2>
              <p className="text-[11px] text-zinc-400">
                Stage 1 builds a beat-synced editing plan on your shared timeline · Stage 2 renders the MP4 via FFmpeg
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

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
          {/* A. Source Videos */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-medium text-zinc-200">
                1. Source Footage ({selectedVideoIds.length}/{visualAssets.length} selected)
              </span>
              {unanalyzedSelectedVideos.length > 0 && (
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={analyzingMissing}
                  onClick={() => void handleAnalyzeMissingVideos()}
                  className="h-7 px-2.5 text-[11px]"
                >
                  {analyzingMissing ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Sparkles className="h-3 w-3" />
                  )}
                  Analyze {unanalyzedSelectedVideos.length} Unanalyzed Video(s)
                </Button>
              )}
            </div>
            <div className="grid max-h-36 grid-cols-2 gap-2 overflow-y-auto rounded-xl border border-zinc-800 bg-[#09090b] p-2.5 sm:grid-cols-3">
              {visualAssets.map((a) => {
                const checked = selectedVideoIds.includes(a.id);
                const analyzed =
                  a.content_type.startsWith("image/") ||
                  analysesByAssetId[a.id]?.status === "completed";
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() =>
                      setSelectedVideoIds((prev) =>
                        prev.includes(a.id)
                          ? prev.filter((id) => id !== a.id)
                          : [...prev, a.id]
                      )
                    }
                    className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left transition ${
                      checked
                        ? "border-blue-500/70 bg-blue-950/30 text-zinc-100"
                        : "border-zinc-800 bg-[#111114] text-zinc-400"
                    }`}
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium">{a.original_filename}</p>
                      <p className="text-[10px] text-zinc-500">
                        {a.duration_seconds ? `${a.duration_seconds.toFixed(1)}s` : "Image"} ·{" "}
                        {analyzed ? "Analyzed" : "Needs analysis"}
                      </p>
                    </div>
                    {checked && <Check className="h-3.5 w-3.5 shrink-0 text-blue-400" />}
                  </button>
                );
              })}
            </div>
          </div>

          {/* B. Soundtrack + Local Beat Visualization */}
          <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-[#09090b] p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-medium text-zinc-200">
                <Music className="h-4 w-4 text-emerald-400" />
                2. Background Soundtrack & Beat Detection
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={soundtrackId}
                  onChange={(e) => {
                    setMusicAnalysis(null);
                    setSoundtrackId(e.target.value);
                  }}
                  className="h-8 rounded-lg border border-zinc-800 bg-[#111114] px-2.5 text-xs text-zinc-200"
                >
                  <option value="">No background music</option>
                  {audioAssets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.original_filename} ({a.duration_seconds?.toFixed(1) ?? "?"}s)
                    </option>
                  ))}
                </select>
                {soundtrackId && (
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    disabled={analyzingMusic}
                    onClick={() => void handleAnalyzeBeats()}
                    className="h-8 px-3 text-xs"
                  >
                    {analyzingMusic ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Activity className="h-3.5 w-3.5" />
                    )}
                    {musicAnalysis ? "Re-analyze Beats" : "Analyze Beats"}
                  </Button>
                )}
              </div>
            </div>

            {activeMusicAnalysis && (
              <div className="space-y-2 pt-1">
                <div className="flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                  <span>
                    BPM:{" "}
                    <strong className="text-zinc-100">
                      {activeMusicAnalysis.estimated_bpm ?? "Uncertain"}
                    </strong>
                  </span>
                  <span>
                    Beats:{" "}
                    <strong className="text-zinc-100">
                      {activeMusicAnalysis.beat_timestamps.length}
                    </strong>
                  </span>
                  <span>
                    Confidence:{" "}
                    <strong
                      className={
                        activeMusicAnalysis.is_reliable
                          ? "text-emerald-400"
                          : "text-amber-400"
                      }
                    >
                      {Math.round(activeMusicAnalysis.confidence * 100)}% (
                      {activeMusicAnalysis.is_reliable ? "Reliable" : "Low"})
                    </strong>
                  </span>
                  <span>Duration: {activeMusicAnalysis.duration.toFixed(1)}s</span>
                </div>

                {/* Waveform + Beat Markers */}
                <div className="relative flex h-12 items-end gap-[2px] overflow-hidden rounded-lg border border-zinc-800/80 bg-[#111114] px-2 py-1.5">
                  {activeMusicAnalysis.waveform_peaks.map((pk, idx) => (
                    <div
                      key={idx}
                      style={{ height: `${Math.max(8, Math.round(pk * 100))}%` }}
                      className="flex-1 rounded-sm bg-emerald-500/60"
                    />
                  ))}
                  {activeMusicAnalysis.duration > 0 &&
                    activeMusicAnalysis.beat_timestamps.map((bt, idx) => (
                      <div
                        key={idx}
                        style={{
                          left: `${Math.min(100, (bt / activeMusicAnalysis.duration) * 100)}%`,
                        }}
                        className="pointer-events-none absolute top-0 bottom-0 w-px bg-amber-400/75"
                      />
                    ))}
                </div>
              </div>
            )}
          </div>

          {/* C–H. Duration, Aspect Ratio, Style, Transitions, Beat Sync, Captions */}
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <span className="font-medium text-zinc-300">Duration (sec)</span>
              <div className="flex flex-wrap gap-1.5">
                {DURATION_PRESETS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => {
                      setDurationPreset(d);
                      setCustomDuration(String(d));
                    }}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] ${
                      Number(customDuration) === d
                        ? "border-blue-500 bg-blue-600/20 text-blue-300"
                        : "border-zinc-800 bg-[#09090b] text-zinc-400"
                    }`}
                  >
                    {d}s
                  </button>
                ))}
                <input
                  type="number"
                  min={3}
                  max={600}
                  value={customDuration}
                  onChange={(e) => setCustomDuration(e.target.value)}
                  className="w-16 rounded-lg border border-zinc-800 bg-[#09090b] px-2 py-1 text-xs text-zinc-100"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="font-medium text-zinc-300">Aspect Ratio</span>
              <div className="flex gap-1.5">
                {(["9:16", "16:9", "1:1"] as const).map((ar) => (
                  <button
                    key={ar}
                    type="button"
                    onClick={() => setAspectRatio(ar)}
                    className={`flex-1 rounded-lg border py-1 text-[11px] ${
                      aspectRatio === ar
                        ? "border-blue-500 bg-blue-600/20 text-blue-300"
                        : "border-zinc-800 bg-[#09090b] text-zinc-400"
                    }`}
                  >
                    {ar}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="font-medium text-zinc-300">Editing Style</span>
              <select
                value={editingStyle}
                onChange={(e) => setEditingStyle(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-xs text-zinc-200"
              >
                {EDITING_STYLES.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <span className="font-medium text-zinc-300">Transition Intensity</span>
              <div className="flex gap-1.5">
                {(["minimal", "balanced", "dynamic"] as const).map((ti) => (
                  <button
                    key={ti}
                    type="button"
                    onClick={() => setTransitionIntensity(ti)}
                    className={`flex-1 rounded-lg border py-1 text-[11px] capitalize ${
                      transitionIntensity === ti
                        ? "border-blue-500 bg-blue-600/20 text-blue-300"
                        : "border-zinc-800 bg-[#09090b] text-zinc-400"
                    }`}
                  >
                    {ti}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="font-medium text-zinc-300">Beat Synchronization</span>
              <div className="flex items-center gap-2">
                <label className="flex items-center gap-1.5 text-zinc-300">
                  <input
                    type="checkbox"
                    checked={beatSyncEnabled}
                    onChange={(e) => setBeatSyncEnabled(e.target.checked)}
                  />
                  Sync cuts
                </label>
                <select
                  disabled={!beatSyncEnabled}
                  value={beatSyncStrength}
                  onChange={(e) =>
                    setBeatSyncStrength(
                      e.target.value as "loose" | "balanced" | "strict"
                    )
                  }
                  className="h-7 flex-1 rounded-lg border border-zinc-800 bg-[#09090b] px-2 text-xs text-zinc-200 disabled:opacity-50"
                >
                  <option value="loose">Loose</option>
                  <option value="balanced">Balanced</option>
                  <option value="strict">Strict</option>
                </select>
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="font-medium text-zinc-300">Captions</span>
              <select
                value={captionStyle}
                onChange={(e) =>
                  setCaptionStyle(
                    e.target.value as
                      | "off"
                      | "classic"
                      | "bold"
                      | "karaoke"
                      | "minimal"
                      | "pop"
                  )
                }
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-xs text-zinc-200"
              >
                <option value="off">Off</option>
                <option value="classic">Classic</option>
                <option value="bold">Bold</option>
                <option value="karaoke">Karaoke</option>
                <option value="minimal">Minimal</option>
                <option value="pop">Pop</option>
              </select>
            </div>
          </div>

          {/* G. Audio Mixing Controls */}
          <div className="grid gap-4 rounded-xl border border-zinc-800 bg-[#09090b] p-3.5 sm:grid-cols-2">
            <label className="space-y-1">
              <div className="flex justify-between text-[11px] text-zinc-400">
                <span>Music Volume</span>
                <span className="font-mono">{Math.round(bgVolume * 100)}%</span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={bgVolume}
                onChange={(e) => setBgVolume(Number(e.target.value))}
                className="w-full accent-emerald-500"
              />
            </label>
            <label className="space-y-1">
              <div className="flex justify-between text-[11px] text-zinc-400">
                <span>Original Video Audio</span>
                <span className="font-mono">
                  {muteOrig ? "Muted" : `${Math.round(origVolume * 100)}%`}
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={1.5}
                step={0.05}
                disabled={muteOrig}
                value={origVolume}
                onChange={(e) => setOrigVolume(Number(e.target.value))}
                className="w-full accent-blue-500 disabled:opacity-40"
              />
            </label>
            <div className="flex flex-wrap gap-4 sm:col-span-2">
              <label className="flex items-center gap-1.5 text-[11px] text-zinc-300">
                <input
                  type="checkbox"
                  checked={muteOrig}
                  onChange={(e) => setMuteOrig(e.target.checked)}
                />
                Mute original audio (music-only edit)
              </label>
              <label className="flex items-center gap-1.5 text-[11px] text-zinc-300">
                <input
                  type="checkbox"
                  disabled={muteOrig}
                  checked={preserveSpeech}
                  onChange={(e) => setPreserveSpeech(e.target.checked)}
                />
                Preserve speech
              </label>
              <label className="flex items-center gap-1.5 text-[11px] text-zinc-300">
                <input
                  type="checkbox"
                  disabled={muteOrig}
                  checked={duckUnderSpeech}
                  onChange={(e) => setDuckUnderSpeech(e.target.checked)}
                />
                Duck music under speech
              </label>
            </div>
          </div>

          {/* I. Prompt */}
          <div className="space-y-1.5">
            <span className="font-medium text-zinc-300">
              Editing Instructions
            </span>
            <textarea
              rows={3}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="w-full resize-none rounded-xl border border-zinc-800 bg-[#09090b] p-3 text-xs text-zinc-100 focus:border-blue-500 focus:outline-none"
              placeholder="Describe the reel, pacing, opening hook, transitions, and ending..."
            />
          </div>

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-red-900/60 bg-red-950/40 px-3.5 py-2.5 text-xs text-red-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
              <span>{error}</span>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2.5 border-t border-zinc-800 px-5 py-3.5">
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
            Generate Plan to Timeline
          </Button>
          <Button
            type="button"
            disabled={running}
            onClick={() => void handleSubmit(true)}
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
            Auto Edit & Render MP4
          </Button>
        </div>
      </div>
    </div>
  );
}
