"use client";

import { useState } from "react";
import {
  AlertCircle,
  Captions,
  Loader2,
  Mic,
  RefreshCw,
  VolumeX,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { MediaAsset } from "@/types/media";
import type { TranscriptionRead } from "@/types/transcription";

interface AudioCaptionsPanelProps {
  assets: MediaAsset[];
  transcriptsByAssetId: Record<string, TranscriptionRead>;
  onTranscribeAsset: (
    assetId: string,
    refresh?: boolean,
    diarize?: boolean
  ) => Promise<void>;
  onTranscribeAll: (diarize?: boolean) => Promise<void>;
  onRomanizeAsset: (assetId: string, force?: boolean) => Promise<void>;
}

export function AudioCaptionsPanel({
  assets,
  transcriptsByAssetId,
  onTranscribeAsset,
  onTranscribeAll,
  onRomanizeAsset,
}: AudioCaptionsPanelProps) {
  const [diarize, setDiarize] = useState(false);
  const [busyAll, setBusyAll] = useState(false);
  const [busyAssetId, setBusyAssetId] = useState<string | null>(null);
  const [romanizingId, setRomanizingId] = useState<string | null>(null);
  const [scriptViewByAsset, setScriptViewByAsset] = useState<
    Record<string, "roman" | "original">
  >({});
  const [error, setError] = useState<string | null>(null);

  const activeCount = assets.filter((a) => {
    const st = transcriptsByAssetId[a.id]?.status;
    return st === "pending" || st === "processing";
  }).length;

  async function handleTranscribeAllClick() {
    setBusyAll(true);
    setError(null);
    try {
      await onTranscribeAll(diarize);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start transcription."
      );
    } finally {
      setBusyAll(false);
    }
  }

  async function handleSingle(assetId: string, refresh = false) {
    setBusyAssetId(assetId);
    setError(null);
    try {
      await onTranscribeAsset(assetId, refresh, diarize);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to transcribe asset."
      );
    } finally {
      setBusyAssetId(null);
    }
  }

  async function handleRomanize(assetId: string, force = false) {
    setRomanizingId(assetId);
    setError(null);
    try {
      await onRomanizeAsset(assetId, force);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to romanize transcript."
      );
    } finally {
      setRomanizingId(null);
    }
  }

  return (
    <section className="space-y-4 border-t border-zinc-800/80 pt-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
            <Captions className="h-4 w-4 text-blue-500" />
            Audio &amp; Captions (ElevenLabs Scribe)
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Extract source audio and generate word-level transcripts for
            synchronized subtitles.
          </p>
        </div>

        {assets.length > 0 && (
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs text-zinc-400">
              <input
                type="checkbox"
                checked={diarize}
                onChange={(e) => setDiarize(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-900"
              />
              Speaker diarization
            </label>
            <Button
              size="sm"
              disabled={busyAll || activeCount > 0}
              onClick={handleTranscribeAllClick}
            >
              {busyAll || activeCount > 0 ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Mic className="h-3.5 w-3.5" />
              )}
              {activeCount > 0 ? "Transcribing..." : "Transcribe All"}
            </Button>
          </div>
        )}
      </div>

      {error && (
        <div className="flex items-center gap-2.5 rounded-lg border border-red-900/60 bg-red-950/40 px-4 py-3 text-xs text-red-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
          <span>{error}</span>
        </div>
      )}

      {assets.length === 0 ? (
        <div className="rounded-lg border border-dashed border-zinc-800 bg-[#111114] px-6 py-10 text-center text-xs text-zinc-400">
          Upload video clips above to inspect audio tracks and generate
          transcripts.
        </div>
      ) : (
        <div className="space-y-3">
          {assets.map((asset) => {
            const tr = transcriptsByAssetId[asset.id];
            const hasAudio = Boolean(asset.audio_codec);
            const isRunning =
              tr?.status === "pending" || tr?.status === "processing";
            const isBusy = busyAssetId === asset.id || isRunning;

            return (
              <div
                key={asset.id}
                className="rounded-lg border border-zinc-800 bg-[#111114] p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="text-sm font-medium text-zinc-100">
                      {asset.original_filename}
                    </span>
                    {hasAudio ? (
                      <Badge variant="default">
                        Audio: {asset.audio_codec?.toUpperCase()}
                      </Badge>
                    ) : (
                      <Badge variant="muted">
                        <VolumeX className="h-3 w-3" />
                        No audio stream
                      </Badge>
                    )}
                    {tr ? (
                      <Badge
                        variant={
                          tr.status === "completed" ? "success" : "muted"
                        }
                      >
                        {tr.status.replaceAll("_", " ")}
                      </Badge>
                    ) : (
                      <Badge variant="muted">Not transcribed</Badge>
                    )}
                    {tr?.detected_language && (
                      <span className="text-xs text-zinc-400 uppercase">
                        {tr.detected_language}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    {hasAudio && !tr && (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={isBusy}
                        onClick={() => handleSingle(asset.id, false)}
                      >
                        <Mic className="h-3.5 w-3.5" />
                        Transcribe
                      </Button>
                    )}
                    {hasAudio && tr?.status === "failed" && (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={isBusy}
                        onClick={() => handleSingle(asset.id, true)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        Retry
                      </Button>
                    )}
                    {hasAudio &&
                      (tr?.status === "completed" ||
                        tr?.status === "no_speech_detected") && (
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={isBusy}
                          onClick={() => handleSingle(asset.id, true)}
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          Refresh
                        </Button>
                      )}
                  </div>
                </div>

                {!hasAudio && (
                  <p className="mt-2 text-xs text-zinc-500">
                    This clip has no audio stream. You can still render it
                    without subtitles.
                  </p>
                )}

                {isRunning && tr && (
                  <div className="mt-3 space-y-1.5">
                    <div className="flex items-center justify-between text-xs text-zinc-400">
                      <span className="flex items-center gap-1.5">
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-400" />
                        {tr.status === "pending"
                          ? "Queued — waiting for background worker (python -m app.workers.runner)"
                          : tr.stage.replaceAll("_", " ")}
                      </span>
                      <span>{tr.progress_percent}%</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                      <div
                        className="h-full bg-blue-500 transition-all duration-200"
                        style={{ width: `${tr.progress_percent}%` }}
                      />
                    </div>
                  </div>
                )}

                {tr?.status === "failed" && tr.error_message && (
                  <p className="mt-2 text-xs text-red-400">
                    {tr.error_message}
                  </p>
                )}

                {tr?.status === "no_speech_detected" && (
                  <p className="mt-2 text-xs text-zinc-400">
                    No recognizable speech was detected in this audio track.
                  </p>
                )}

                {tr?.status === "completed" && tr.full_text && (
                  <div className="mt-3 space-y-2.5 border-t border-zinc-800/80 pt-3">
                    {(tr.romanized_text ||
                      tr.detected_language?.toLowerCase().startsWith("hi")) && (
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-[11px]">
                          <span className="text-zinc-500">
                            Caption Text Format:
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setScriptViewByAsset((prev) => ({
                                ...prev,
                                [asset.id]: "roman",
                              }))
                            }
                            className={`rounded border px-2 py-0.5 transition-colors ${
                              (scriptViewByAsset[asset.id] ??
                                tr.default_caption_script) === "roman"
                                ? "border-blue-500 bg-blue-600/20 text-blue-300"
                                : "border-zinc-800 bg-zinc-900 text-zinc-400"
                            }`}
                          >
                            Roman Hindi (Hinglish)
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setScriptViewByAsset((prev) => ({
                                ...prev,
                                [asset.id]: "original",
                              }))
                            }
                            className={`rounded border px-2 py-0.5 transition-colors ${
                              (scriptViewByAsset[asset.id] ??
                                tr.default_caption_script) === "original"
                                ? "border-blue-500 bg-blue-600/20 text-blue-300"
                                : "border-zinc-800 bg-zinc-900 text-zinc-400"
                            }`}
                          >
                            Original Script
                          </button>
                        </div>

                        {tr.romanization_status !== "completed" && (
                          <Button
                            type="button"
                            size="sm"
                            variant="secondary"
                            disabled={romanizingId === asset.id}
                            onClick={() => handleRomanize(asset.id, true)}
                            className="h-6 px-2 text-[11px]"
                          >
                            {romanizingId === asset.id
                              ? "Romanizing..."
                              : tr.romanization_status === "failed"
                              ? "Retry Romanization"
                              : "Generate Roman Hindi"}
                          </Button>
                        )}
                      </div>
                    )}

                    {tr.romanization_status === "failed" &&
                      tr.romanization_error && (
                        <p className="text-[11px] text-amber-400">
                          Romanization warning: {tr.romanization_error} (Original
                          transcript preserved)
                        </p>
                      )}

                    <p className="text-xs leading-relaxed text-zinc-200">
                      {(scriptViewByAsset[asset.id] ??
                        tr.default_caption_script) === "roman" &&
                      tr.romanized_text
                        ? tr.romanized_text
                        : tr.full_text}
                    </p>

                    {tr.romanized_text && (
                      <p className="text-[11px] leading-relaxed text-zinc-500">
                        Original: {tr.full_text}
                      </p>
                    )}

                    <div className="flex flex-wrap gap-1.5">
                      {tr.speakers.map((sp) => (
                        <Badge key={sp} variant="default">
                          {sp}
                        </Badge>
                      ))}
                      {tr.audio_events.map((ev, idx) => (
                        <Badge key={`ev-${idx}`} variant="muted">
                          Event: {ev.text}
                        </Badge>
                      ))}
                    </div>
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
