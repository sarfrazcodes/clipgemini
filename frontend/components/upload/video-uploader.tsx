"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  FileVideo,
  RotateCcw,
  UploadCloud,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient, type UploadRequestHandle } from "@/services/api";
import type { UploadTaskItem } from "@/types/media";
import { cn } from "@/lib/utils";

const MAX_CONCURRENT_UPLOADS = 2;
const ACCEPTED_EXTENSIONS = [".mp4", ".mov", ".webm", ".mkv"];

interface VideoUploaderProps {
  projectId: string;
  onUploadComplete: () => void;
  fileInputRef?: React.RefObject<HTMLInputElement | null>;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function VideoUploader({
  projectId,
  onUploadComplete,
  fileInputRef: externalInputRef,
}: VideoUploaderProps) {
  const internalInputRef = useRef<HTMLInputElement | null>(null);
  const inputRef = externalInputRef ?? internalInputRef;

  const [isDragging, setIsDragging] = useState(false);
  const [tasks, setTasks] = useState<UploadTaskItem[]>([]);
  const activeHandlesRef = useRef<Map<string, UploadRequestHandle>>(new Map());
  const activeIdsRef = useRef<Set<string>>(new Set());

  const updateTask = useCallback(
    (taskId: string, updater: (prev: UploadTaskItem) => UploadTaskItem) => {
      setTasks((prev) =>
        prev.map((item) => (item.id === taskId ? updater(item) : item))
      );
    },
    []
  );

  const enqueueFiles = useCallback((files: FileList | File[]) => {
    const incoming: UploadTaskItem[] = Array.from(files).map((file) => ({
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
      file,
      filename: file.name,
      sizeBytes: file.size,
      progress: 0,
      status: "queued",
    }));

    if (incoming.length > 0) {
      setTasks((prev) => [...incoming, ...prev]);
    }
  }, []);

  useEffect(() => {
    const runningCount = activeIdsRef.current.size;
    if (runningCount >= MAX_CONCURRENT_UPLOADS) return;

    const queued = tasks.filter(
      (t) => t.status === "queued" && !activeIdsRef.current.has(t.id)
    );
    const availableSlots = MAX_CONCURRENT_UPLOADS - runningCount;
    const toStart = queued.slice(0, availableSlots);

    for (const task of toStart) {
      activeIdsRef.current.add(task.id);
      updateTask(task.id, (prev) => ({
        ...prev,
        status: "uploading",
        progress: 0,
        error: undefined,
      }));

      const handle = apiClient.uploadProjectAsset(
        projectId,
        task.file,
        (percent) => {
          updateTask(task.id, (prev) =>
            prev.status === "uploading" ? { ...prev, progress: percent } : prev
          );
        }
      );
      activeHandlesRef.current.set(task.id, handle);

      handle.promise
        .then(() => {
          updateTask(task.id, (prev) => ({
            ...prev,
            status: "completed",
            progress: 100,
          }));
          onUploadComplete();
        })
        .catch((err) => {
          const message =
            err instanceof Error ? err.message : "Upload failed.";
          const wasCancelled = message === "Upload cancelled.";
          updateTask(task.id, (prev) => ({
            ...prev,
            status: wasCancelled ? "cancelled" : "failed",
            error: wasCancelled ? undefined : message,
          }));
        })
        .finally(() => {
          activeHandlesRef.current.delete(task.id);
          activeIdsRef.current.delete(task.id);
        });
    }
  }, [tasks, projectId, onUploadComplete, updateTask]);

  function handleCancel(taskId: string) {
    const handle = activeHandlesRef.current.get(taskId);
    if (handle) {
      handle.abort();
      return;
    }
    updateTask(taskId, (prev) => ({
      ...prev,
      status: "cancelled",
    }));
  }

  function handleRetry(taskId: string) {
    updateTask(taskId, (prev) => ({
      ...prev,
      status: "queued",
      progress: 0,
      error: undefined,
    }));
  }

  function handleDismiss(taskId: string) {
    setTasks((prev) => prev.filter((item) => item.id !== taskId));
  }

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    if (event.dataTransfer.files?.length) {
      enqueueFiles(event.dataTransfer.files);
    }
  }

  return (
    <section className="space-y-4">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={cn(
          "flex flex-col items-center justify-center rounded-lg border border-dashed px-6 py-10 text-center transition-colors",
          isDragging
            ? "border-blue-500 bg-blue-950/20"
            : "border-zinc-800 bg-[#111114] hover:border-zinc-700"
        )}
      >
        <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-900 text-zinc-300">
          <UploadCloud className="h-5 w-5" />
        </div>
        <h3 className="mt-3 text-sm font-medium text-zinc-100">
          Drop raw video clips here
        </h3>
        <p className="mt-1 text-xs text-zinc-400">
          Supported formats: MP4, MOV, WebM, MKV · Up to 200 MB per clip · Max 5
          clips / 500 MB per project
        </p>

        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED_EXTENSIONS.join(",")}
          className="hidden"
          onChange={(e) => {
            if (e.target.files?.length) {
              enqueueFiles(e.target.files);
              e.target.value = "";
            }
          }}
        />

        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="mt-4"
          onClick={() => inputRef.current?.click()}
        >
          Browse Files
        </Button>
      </div>

      {tasks.length > 0 && (
        <div className="space-y-2 rounded-lg border border-zinc-800 bg-[#111114] p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span className="font-medium text-zinc-200">Upload Queue</span>
            <span>{tasks.length} file(s)</span>
          </div>

          <div className="space-y-2">
            {tasks.map((task) => (
              <div
                key={task.id}
                className="rounded-md border border-zinc-800/80 bg-[#09090b] p-3"
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <FileVideo className="h-4 w-4 shrink-0 text-zinc-400" />
                    <span className="truncate text-xs font-medium text-zinc-200">
                      {task.filename}
                    </span>
                    <span className="shrink-0 text-xs text-zinc-500">
                      {formatBytes(task.sizeBytes)}
                    </span>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    {task.status === "queued" && (
                      <span className="text-xs text-zinc-400">Queued</span>
                    )}
                    {task.status === "uploading" && (
                      <span className="text-xs font-medium text-blue-400">
                        {task.progress}%
                      </span>
                    )}
                    {task.status === "completed" && (
                      <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Uploaded
                      </span>
                    )}
                    {task.status === "failed" && (
                      <span className="inline-flex items-center gap-1 text-xs text-red-400">
                        <AlertCircle className="h-3.5 w-3.5" />
                        Failed
                      </span>
                    )}
                    {task.status === "cancelled" && (
                      <span className="text-xs text-zinc-500">Cancelled</span>
                    )}

                    {(task.status === "uploading" || task.status === "queued") && (
                      <button
                        type="button"
                        onClick={() => handleCancel(task.id)}
                        title="Cancel upload"
                        className="rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}

                    {(task.status === "failed" || task.status === "cancelled") && (
                      <button
                        type="button"
                        onClick={() => handleRetry(task.id)}
                        title="Retry upload"
                        className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                      </button>
                    )}

                    {(task.status === "completed" ||
                      task.status === "failed" ||
                      task.status === "cancelled") && (
                      <button
                        type="button"
                        onClick={() => handleDismiss(task.id)}
                        title="Dismiss"
                        className="rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                {task.status === "uploading" && (
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                    <div
                      className="h-full bg-blue-500 transition-all duration-150"
                      style={{ width: `${task.progress}%` }}
                    />
                  </div>
                )}

                {task.error && (
                  <p className="mt-1.5 text-xs text-red-400">{task.error}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
