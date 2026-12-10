"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Film,
  Maximize2,
  Pause,
  Play,
  SquareDashed,
} from "lucide-react";
import { resolveActiveVisualClip } from "@/lib/timeline-preview";
import { apiClient } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type { MediaAsset } from "@/types/media";
import { cn } from "@/lib/utils";

interface VideoPreviewPanelProps {
  assetsById: Record<string, MediaAsset>;
  onEditCaption?: (captionId: string) => void;
}

export function VideoPreviewPanel({
  assetsById,
  onEditCaption,
}: VideoPreviewPanelProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const bgAudioRef = useRef<HTMLAudioElement | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const triggeredSfxRef = useRef<Set<string>>(new Set());
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);

  const [showSafeZone, setShowSafeZone] = useState(false);
  const [fitCover, setFitCover] = useState(false);

  const {
    planDoc,
    playheadSec,
    isPlaying,
    setPlayheadSec,
    setIsPlaying,
    setAspectRatio,
    updateCaption,
  } = useStudioStore();

  const resolved = useMemo(
    () => resolveActiveVisualClip(planDoc.clips, playheadSec),
    [planDoc.clips, playheadSec]
  );

  const activeClip = resolved?.clip ?? null;
  const targetSourceTime = resolved?.targetSourceTime ?? 0;
  const activeAsset = activeClip ? assetsById[activeClip.asset_id] ?? null : null;

  const activeCaption = useMemo(() => {
    if (!planDoc.subtitles.enabled) return null;
    return (
      planDoc.captions.find(
        (cap) =>
          cap.enabled &&
          playheadSec >= cap.start_time &&
          playheadSec <= cap.end_time
      ) ?? null
    );
  }, [planDoc.captions, planDoc.subtitles.enabled, playheadSec]);

  // Playback loop advancing playhead smoothly across sequential timeline clips
  useEffect(() => {
    if (!isPlaying) return;
    const total = planDoc.estimated_duration_seconds;
    if (total <= 0) {
      setIsPlaying(false);
      return;
    }

    let last = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      const cur = useStudioStore.getState().playheadSec;
      const next = cur + dt;
      if (next >= total) {
        setPlayheadSec(total);
        setIsPlaying(false);
        return;
      }
      setPlayheadSec(next);
      rafId = requestAnimationFrame(tick);
    };

    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [isPlaying, planDoc.estimated_duration_seconds, setPlayheadSec, setIsPlaying]);

  // Sync HTML5 video element to activeClip & targetSourceTime
  useEffect(() => {
    const vid = videoRef.current;
    if (!vid || !activeClip || activeClip.item_type !== "video") return;

    const muteOrig = Boolean(planDoc.background_music?.mute_original_audio);
    const origScale = planDoc.background_music?.original_audio_volume ?? 1.0;

    vid.playbackRate = activeClip.playback_speed;
    vid.muted = activeClip.muted || muteOrig;
    vid.volume = Math.min(1, Math.max(0, activeClip.volume * origScale));

    if (vid.readyState >= 1 && Math.abs(vid.currentTime - targetSourceTime) > 0.25) {
      vid.currentTime = targetSourceTime;
    }

    if (isPlaying && vid.paused) {
      void vid.play().catch(() => {});
    } else if (!isPlaying && !vid.paused) {
      vid.pause();
    }
  }, [activeClip, targetSourceTime, isPlaying, planDoc.background_music]);

  // Sync background music <audio> element with timeline playhead & playback state
  useEffect(() => {
    const aud = bgAudioRef.current;
    const bg = planDoc.background_music;
    if (!aud || !bg?.asset_id) return;

    aud.volume = Math.min(1, Math.max(0, bg.volume ?? 0.35));
    aud.loop = Boolean(bg.loop_to_fit);
    const targetAudioTime = Math.max(0, playheadSec + (bg.start_offset_seconds ?? 0));

    if (aud.readyState >= 1 && Math.abs(aud.currentTime - targetAudioTime) > 0.25) {
      aud.currentTime = targetAudioTime;
    }

    if (isPlaying && aud.paused) {
      void aud.play().catch(() => {});
    } else if (!isPlaying && !aud.paused) {
      aud.pause();
    }
  }, [isPlaying, playheadSec, planDoc.background_music]);

  // Trigger lightweight Web Audio API preview for SFX events during playback
  useEffect(() => {
    if (!isPlaying) {
      triggeredSfxRef.current.clear();
      return;
    }
    const events = planDoc.sfx_events ?? [];
    if (events.length === 0) return;

    for (let i = 0; i < events.length; i++) {
      const ev = events[i];
      const key = `${i}-${ev.time_sec}`;
      if (
        !triggeredSfxRef.current.has(key) &&
        playheadSec >= ev.time_sec &&
        playheadSec <= ev.time_sec + 0.12
      ) {
        triggeredSfxRef.current.add(key);
        try {
          const Ctx =
            window.AudioContext ||
            (window as unknown as { webkitAudioContext: typeof AudioContext })
              .webkitAudioContext;
          if (!Ctx) continue;
          if (!audioCtxRef.current) audioCtxRef.current = new Ctx();
          const ctx = audioCtxRef.current;
          if (ctx.state === "suspended") void ctx.resume();

          const now = ctx.currentTime;
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = ev.sfx_type === "bass_drop" || ev.sfx_type === "impact" ? "sine" : "triangle";
          osc.frequency.setValueAtTime(
            ev.sfx_type === "bass_drop"
              ? 110
              : ev.sfx_type === "pop"
              ? 560
              : ev.sfx_type === "riser"
              ? 220
              : 320,
            now
          );
          if (ev.sfx_type === "bass_drop") {
            osc.frequency.exponentialRampToValueAtTime(42, now + 0.35);
          } else if (ev.sfx_type === "riser") {
            osc.frequency.exponentialRampToValueAtTime(680, now + 0.45);
          }
          gain.gain.setValueAtTime(Math.min(0.4, ev.volume * 0.4), now);
          gain.gain.exponentialRampToValueAtTime(0.001, now + Math.min(0.5, ev.duration_sec));
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(now);
          osc.stop(now + Math.min(0.5, ev.duration_sec));
        } catch {
          // Ignore browser autoplay/WebAudio restrictions
        }
      }
    }
  }, [isPlaying, playheadSec, planDoc.sfx_events]);

  const innerCanvasClass =
    planDoc.aspect_ratio === "9:16"
      ? "aspect-[9/16] h-full max-h-full max-w-full w-auto"
      : planDoc.aspect_ratio === "1:1"
      ? "aspect-square h-full max-h-full max-w-full w-auto"
      : "aspect-video h-full w-full max-h-full max-w-full";

  return (
    <div
      ref={containerRef}
      className="flex min-h-0 flex-1 flex-col items-center justify-between overflow-hidden bg-[#09090b] px-4 py-3"
    >
      {planDoc.background_music?.asset_id && (
        <audio
          ref={bgAudioRef}
          key={planDoc.background_music.asset_id}
          src={apiClient.getAssetPreviewUrl(planDoc.background_music.asset_id)}
          preload="auto"
          onLoadedMetadata={() => {
            const aud = bgAudioRef.current;
            const bg = planDoc.background_music;
            if (aud && bg) {
              aud.volume = Math.min(1, Math.max(0, bg.volume ?? 0.35));
              aud.currentTime = Math.max(
                0,
                playheadSec + (bg.start_offset_seconds ?? 0)
              );
              if (isPlaying) void aud.play().catch(() => {});
            }
          }}
        />
      )}
      {/* Fixed Landscape Preview Stage: outer 16:9 monitor stays fixed while video/canvas resizes inside */}
      <div className="flex min-h-0 w-full flex-1 items-center justify-center overflow-hidden">
        <div className="relative flex aspect-video h-full max-h-full max-w-full items-center justify-center overflow-hidden rounded-xl border border-zinc-800/90 bg-black shadow-2xl">
          <div
            ref={canvasRef}
            className={cn(
              "relative flex items-center justify-center overflow-hidden bg-black",
              innerCanvasClass
            )}
          >
            {activeClip ? (
              activeClip.item_type === "image" ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={apiClient.getAssetThumbnailUrl(activeClip.asset_id)}
                  alt={activeClip.original_filename || "Image clip"}
                  className={cn(
                    "h-full w-full",
                    fitCover || activeClip.fit_mode === "cover"
                      ? "object-cover"
                      : "object-contain"
                  )}
                />
              ) : (
                <video
                  ref={videoRef}
                  key={activeClip.asset_id}
                  src={apiClient.getAssetPreviewUrl(activeClip.asset_id)}
                  preload="auto"
                  onLoadedMetadata={() => {
                    const vid = videoRef.current;
                    if (vid) {
                      vid.currentTime = targetSourceTime;
                      if (isPlaying) void vid.play().catch(() => {});
                    }
                  }}
                  className={cn(
                    "h-full w-full",
                    fitCover || activeClip.fit_mode === "cover"
                      ? "object-cover"
                      : "object-contain"
                  )}
                />
              )
            ) : (
              <div className="flex flex-col items-center gap-2 text-zinc-600">
                <Film className="h-8 w-8" />
                <span className="text-xs">
                  Add a video or image clip to preview
                </span>
              </div>
            )}

            {/* Real-time Synchronized Caption Overlay (click to edit, drag to reposition) */}
            {activeCaption && (
              <div
                onMouseDown={(e) => {
                  e.stopPropagation();
                  const canvasEl = canvasRef.current;
                  if (!canvasEl) return;
                  const rect = canvasEl.getBoundingClientRect();
                  const startX = e.clientX;
                  const startY = e.clientY;
                  let moved = false;

                  const onMove = (ev: MouseEvent) => {
                    if (
                      Math.abs(ev.clientX - startX) > 4 ||
                      Math.abs(ev.clientY - startY) > 4
                    ) {
                      moved = true;
                    }
                    if (!moved || rect.width <= 0 || rect.height <= 0) return;
                    const xPct = Math.max(
                      5,
                      Math.min(95, ((ev.clientX - rect.left) / rect.width) * 100)
                    );
                    const yPct = Math.max(
                      5,
                      Math.min(95, ((ev.clientY - rect.top) / rect.height) * 100)
                    );
                    updateCaption(activeCaption.caption_id, {
                      position_x: Math.round(xPct),
                      position_y: Math.round(yPct),
                    });
                  };

                  const onUp = () => {
                    window.removeEventListener("mousemove", onMove);
                    window.removeEventListener("mouseup", onUp);
                    if (!moved) {
                      onEditCaption?.(activeCaption.caption_id);
                    }
                  };

                  window.addEventListener("mousemove", onMove);
                  window.addEventListener("mouseup", onUp);
                }}
                title="Click to edit caption or drag to reposition"
                style={{
                  left: `${activeCaption.position_x ?? 50}%`,
                  top: `${
                    activeCaption.position_y ??
                    (activeCaption.position === "top"
                      ? 12
                      : activeCaption.position === "center"
                      ? 50
                      : 88)
                  }%`,
                  transform: "translate(-50%, -50%)",
                }}
                className="pointer-events-auto absolute flex max-w-[90%] cursor-pointer justify-center rounded px-2 py-0.5 text-center transition hover:ring-1 hover:ring-blue-400/80"
              >
                <span
                  className={cn(
                    "max-w-full leading-snug",
                    activeCaption.style_id === "bold" &&
                      "rounded bg-black/75 px-2.5 py-1 font-bold",
                    activeCaption.style_id === "classic" &&
                      "font-semibold drop-shadow-[0_2px_2px_rgba(0,0,0,0.95)]",
                    activeCaption.style_id === "pop" &&
                      "font-extrabold text-yellow-400 drop-shadow-[0_2px_3px_rgba(0,0,0,0.95)]",
                    activeCaption.style_id === "minimal" && "font-normal",
                    activeCaption.style_id === "karaoke" &&
                      "rounded bg-black/50 px-2 py-0.5 font-bold"
                  )}
                  style={{
                    fontSize: `${Math.max(13, Math.round(activeCaption.font_size * 0.36))}px`,
                    color:
                      activeCaption.style_id === "pop"
                        ? "#FACC15"
                        : activeCaption.text_color,
                  }}
                >
                  {activeCaption.style_id === "karaoke" &&
                  activeCaption.words?.length
                    ? activeCaption.words.map((w, i) => {
                        const isCurrent =
                          playheadSec >= w.start && playheadSec <= w.end;
                        return (
                          <span
                            key={`${w.start}-${i}`}
                            style={{
                              color: isCurrent
                                ? activeCaption.highlight_color
                                : activeCaption.text_color,
                            }}
                          >
                            {w.text}{" "}
                          </span>
                        );
                      })
                    : activeCaption.text}
                </span>
              </div>
            )}
          </div>

          {showSafeZone && (
            <div className="pointer-events-none absolute inset-x-[10%] inset-y-[12%] z-20 rounded border border-dashed border-amber-400/60" />
          )}

          {activeAsset && (
            <span className="pointer-events-none absolute top-2.5 left-2.5 max-w-[60%] truncate rounded-full bg-black/70 px-2.5 py-0.5 font-mono text-[10px] text-zinc-300 backdrop-blur-sm">
              {activeAsset.original_filename}
            </span>
          )}
        </div>
      </div>

      {/* Transport Bar */}
      <div className="mt-2.5 flex w-full max-w-2xl shrink-0 items-center gap-2.5 rounded-md border border-zinc-800 bg-[#111114] px-3 py-1.5">
        <button
          type="button"
          onClick={() => setPlayheadSec(Math.max(0, playheadSec - 1 / 30))}
          className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          title="Step backward 1 frame"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          onClick={() => {
            if (!isPlaying && playheadSec >= planDoc.estimated_duration_seconds) {
              setPlayheadSec(0);
            }
            setIsPlaying(!isPlaying);
          }}
          className="rounded p-1 text-zinc-200 hover:bg-zinc-800"
          aria-label={isPlaying ? "Pause" : "Play"}
        >
          {isPlaying ? (
            <Pause className="h-4 w-4" />
          ) : (
            <Play className="h-4 w-4" />
          )}
        </button>

        <button
          type="button"
          onClick={() =>
            setPlayheadSec(
              Math.min(planDoc.estimated_duration_seconds, playheadSec + 1 / 30)
            )
          }
          className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          title="Step forward 1 frame"
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </button>

        <span className="font-mono text-[11px] text-zinc-300">
          {playheadSec.toFixed(1)}s
        </span>

        <input
          type="range"
          min={0}
          max={Math.max(0.1, planDoc.estimated_duration_seconds)}
          step={0.05}
          value={playheadSec}
          onChange={(e) => setPlayheadSec(Number(e.target.value))}
          className="flex-1"
        />

        <span className="font-mono text-[11px] text-zinc-500">
          {planDoc.estimated_duration_seconds.toFixed(1)}s
        </span>

        <select
          value={planDoc.aspect_ratio}
          onChange={(e) =>
            setAspectRatio(e.target.value as "9:16" | "16:9" | "1:1")
          }
          title="Aspect ratio"
          className="rounded border border-zinc-800 bg-[#09090b] px-1.5 py-0.5 text-[10px] text-zinc-300"
        >
          <option value="9:16">9:16</option>
          <option value="16:9">16:9</option>
          <option value="1:1">1:1</option>
        </select>

        <button
          type="button"
          onClick={() => setFitCover((v) => !v)}
          className={cn(
            "rounded px-1.5 py-0.5 text-[10px] transition-colors",
            fitCover ? "bg-blue-600/20 text-blue-300" : "text-zinc-400 hover:bg-zinc-800"
          )}
          title="Toggle Cover / Contain preview scaling"
        >
          {fitCover ? "Fill" : "Fit"}
        </button>

        <button
          type="button"
          onClick={() => setShowSafeZone((v) => !v)}
          className={cn(
            "rounded p-1 transition-colors",
            showSafeZone
              ? "bg-amber-500/20 text-amber-300"
              : "text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          )}
          title="Toggle Safe-Zone Guides"
        >
          <SquareDashed className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          onClick={() => containerRef.current?.requestFullscreen?.()}
          className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          title="Fullscreen"
        >
          <Maximize2 className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
