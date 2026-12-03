"use client";

import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import { apiClient } from "@/services/api";
import type { MediaAsset } from "@/types/media";

interface VideoPreviewModalProps {
  asset: MediaAsset | null;
  initialTimeSec?: number;
  onClose: () => void;
}

export function VideoPreviewModal({
  asset,
  initialTimeSec = 0,
  onClose,
}: VideoPreviewModalProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    if (!asset) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [asset, onClose]);

  if (!asset) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="video-preview-title"
    >
      <div className="w-full max-w-4xl overflow-hidden rounded-lg border border-zinc-800 bg-[#111114] shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div className="min-w-0">
            <h2
              id="video-preview-title"
              className="truncate text-sm font-semibold text-zinc-100"
            >
              {asset.original_filename}
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              {asset.resolution ?? "Unknown resolution"}
              {asset.frame_rate ? ` · ${asset.frame_rate} fps` : ""}
              {asset.video_codec ? ` · ${asset.video_codec.toUpperCase()}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close preview"
            className="rounded p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="bg-black">
          <video
            ref={videoRef}
            key={`${asset.id}-${initialTimeSec}`}
            src={apiClient.getAssetPreviewUrl(asset.id)}
            controls
            preload="metadata"
            onLoadedMetadata={() => {
              if (videoRef.current && initialTimeSec > 0) {
                videoRef.current.currentTime = initialTimeSec;
              }
            }}
            className="max-h-[70vh] w-full"
          />
        </div>
      </div>
    </div>
  );
}
