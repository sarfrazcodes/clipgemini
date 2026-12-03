"use client";

import { useState } from "react";
import { Film, Play, Trash2, UploadCloud } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { MediaAsset } from "@/types/media";

interface MediaLibraryGridProps {
  assets: MediaAsset[];
  onPreview: (asset: MediaAsset) => void;
  onDelete: (assetId: string) => Promise<void>;
  onBrowseClick: () => void;
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds < 0) return "--:--";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function MediaLibraryGrid({
  assets,
  onPreview,
  onDelete,
  onBrowseClick,
}: MediaLibraryGridProps) {
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [brokenThumbs, setBrokenThumbs] = useState<Set<string>>(new Set());

  if (assets.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-zinc-800 bg-[#111114] px-6 py-14 text-center">
        <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-900 text-zinc-400">
          <Film className="h-5 w-5" />
        </div>
        <h3 className="mt-4 text-sm font-medium text-zinc-100">
          No video clips in this project
        </h3>
        <p className="mt-1 max-w-sm text-xs text-zinc-400">
          Upload raw MP4, MOV, WebM, or MKV clips to build your project media
          library.
        </p>
        <Button size="sm" className="mt-5" onClick={onBrowseClick}>
          <UploadCloud className="h-3.5 w-3.5" />
          Upload Video Clips
        </Button>
      </div>
    );
  }

  async function handleConfirmDelete(assetId: string) {
    setDeletingId(assetId);
    try {
      await onDelete(assetId);
      setConfirmDeleteId(null);
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {assets.map((asset) => {
        const showThumb = asset.has_thumbnail && !brokenThumbs.has(asset.id);
        const isDeleting = deletingId === asset.id;

        return (
          <article
            key={asset.id}
            className="flex flex-col overflow-hidden rounded-lg border border-zinc-800 bg-[#111114]"
          >
            <div className="relative aspect-video w-full bg-zinc-950">
              {showThumb ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={apiClient.getAssetThumbnailUrl(asset.id)}
                  alt={asset.original_filename}
                  className="h-full w-full object-cover"
                  onError={() =>
                    setBrokenThumbs((prev) => new Set(prev).add(asset.id))
                  }
                />
              ) : (
                <div className="flex h-full w-full items-center justify-center text-zinc-600">
                  <Film className="h-8 w-8" />
                </div>
              )}

              <span className="absolute right-2 bottom-2 rounded bg-black/80 px-1.5 py-0.5 text-[11px] font-medium text-zinc-100">
                {formatDuration(asset.duration_seconds)}
              </span>
            </div>

            <div className="flex flex-1 flex-col justify-between p-4">
              <div>
                <div className="flex items-start justify-between gap-2">
                  <h3
                    title={asset.original_filename}
                    className="truncate text-sm font-medium text-zinc-100"
                  >
                    {asset.original_filename}
                  </h3>
                  <Badge variant="success">{asset.upload_status}</Badge>
                </div>

                <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-zinc-400">
                  <span>{asset.resolution ?? "Unknown res"}</span>
                  <span>{formatSize(asset.file_size_bytes)}</span>
                  {asset.video_codec && (
                    <span className="uppercase">{asset.video_codec}</span>
                  )}
                </div>
              </div>

              <div className="mt-4 flex items-center justify-between gap-2 border-t border-zinc-800/80 pt-3">
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => onPreview(asset)}
                >
                  <Play className="h-3.5 w-3.5" />
                  Preview
                </Button>

                {confirmDeleteId !== asset.id ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isDeleting}
                    onClick={() => setConfirmDeleteId(asset.id)}
                    className="text-zinc-400 hover:text-red-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Delete
                  </Button>
                ) : (
                  <div className="flex items-center gap-1.5">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={isDeleting}
                      onClick={() => handleConfirmDelete(asset.id)}
                      className="border-red-900/70 text-red-400 hover:bg-red-950/60"
                    >
                      {isDeleting ? "Deleting..." : "Confirm"}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={isDeleting}
                      onClick={() => setConfirmDeleteId(null)}
                    >
                      Cancel
                    </Button>
                  </div>
                )}
              </div>
            </div>
          </article>
        );
      })}
    </div>
  );
}
