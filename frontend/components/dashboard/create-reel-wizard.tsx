"use client";

import { useRef, useState } from "react";
import {
  AlertCircle,
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  CheckCircle2,
  Clapperboard,
  Film,
  Loader2,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient, type UploadRequestHandle } from "@/services/api";
import type { CreativeMode } from "@/types/creative-brief";

interface QueuedVideoItem {
  id: string;
  file: File;
  progress: number;
  status: "queued" | "uploading" | "completed" | "failed" | "cancelled";
  error?: string;
}

interface CreateReelWizardProps {
  open: boolean;
  onClose: () => void;
  onCompleted: (projectId: string) => void;
}

export function CreateReelWizard({
  open,
  onClose,
  onCompleted,
}: CreateReelWizardProps) {
  const sourceInputRef = useRef<HTMLInputElement | null>(null);
  const refInputRef = useRef<HTMLInputElement | null>(null);
  const activeUploadRef = useRef<UploadRequestHandle | { abort: () => void } | null>(null);

  const [stage, setStage] = useState<1 | 2 | 3>(1);
  const [queuedVideos, setQueuedVideos] = useState<QueuedVideoItem[]>([]);
  const [referenceFile, setReferenceFile] = useState<File | null>(null);
  const [refProgress, setRefProgress] = useState(0);
  const [refStatus, setRefStatus] = useState<
    "idle" | "uploading" | "completed" | "failed"
  >("idle");
  const [refError, setRefError] = useState<string | null>(null);

  const [projectName, setProjectName] = useState("New AI Reel");
  const [creativeMode, setCreativeMode] = useState<CreativeMode>("viral_reel");
  const [targetDuration, setTargetDuration] = useState("30");
  const [platform, setPlatform] = useState("Instagram Reels");
  const [aspectRatio, setAspectRatio] = useState<"9:16" | "16:9" | "1:1">("9:16");
  const [editingStyle, setEditingStyle] = useState("Viral social media");
  const [language, setLanguage] = useState("English");
  const [captionStyle, setCaptionStyle] = useState("bold");
  const [allowStock, setAllowStock] = useState(true);
  const [instructions, setInstructions] = useState(
    "Open with the strongest visual hook in the first 2 seconds, follow reference pacing, sync cuts smoothly, and end cleanly."
  );

  const [submitting, setSubmitting] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [createdProjectId, setCreatedProjectId] = useState<string | null>(null);

  if (!open) return null;

  function addSourceFiles(files: FileList | null) {
    if (!files) return;
    const additions: QueuedVideoItem[] = Array.from(files).map((file, idx) => ({
      id: `${Date.now()}-${idx}-${file.name}`,
      file,
      progress: 0,
      status: "queued",
    }));
    setQueuedVideos((prev) => [...prev, ...additions]);
  }

  function moveVideo(index: number, delta: -1 | 1) {
    setQueuedVideos((prev) => {
      const target = index + delta;
      if (target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(target, 0, item);
      return copy;
    });
  }

  function removeVideo(id: string) {
    setQueuedVideos((prev) => prev.filter((item) => item.id !== id));
  }

  function cancelActiveUpload() {
    activeUploadRef.current?.abort();
    activeUploadRef.current = null;
  }

  async function runSingleUpload(projectId: string, item: QueuedVideoItem) {
    setQueuedVideos((prev) =>
      prev.map((q) =>
        q.id === item.id ? { ...q, status: "uploading", progress: 0, error: undefined } : q
      )
    );
    const handle = apiClient.uploadProjectAsset(
      projectId,
      item.file,
      (pct) => {
        setQueuedVideos((prev) =>
          prev.map((q) => (q.id === item.id ? { ...q, progress: pct } : q))
        );
      },
      "raw_footage"
    );
    activeUploadRef.current = handle;
    try {
      await handle.promise;
      setQueuedVideos((prev) =>
        prev.map((q) =>
          q.id === item.id ? { ...q, status: "completed", progress: 100 } : q
        )
      );
      return true;
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Upload failed.";
      setQueuedVideos((prev) =>
        prev.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: msg.toLowerCase().includes("cancel") ? "cancelled" : "failed",
                error: msg,
              }
            : q
        )
      );
      return false;
    } finally {
      activeUploadRef.current = null;
    }
  }

  async function handleFinishAndLaunch() {
    if (!projectName.trim()) {
      setGlobalError("Project name is required.");
      return;
    }
    setSubmitting(true);
    setGlobalError(null);
    try {
      let pid = createdProjectId;
      if (!pid) {
        const created = await apiClient.createProject({
          name: projectName.trim(),
          description: instructions.trim(),
        });
        pid = created.id;
        setCreatedProjectId(pid);
        await apiClient
          .updateCreativeBrief(pid, {
            creative_mode: creativeMode,
            project_purpose: instructions.trim(),
            platform,
            desired_duration: Number(targetDuration) || 30,
            aspect_ratio: aspectRatio,
            editing_style: editingStyle,
            preferred_language: language,
            additional_instructions: instructions.trim(),
          })
          .catch(() => {});
      }

      let anyFailed = false;
      for (const item of queuedVideos) {
        if (item.status === "completed") continue;
        const ok = await runSingleUpload(pid, item);
        if (!ok) anyFailed = true;
      }

      if (referenceFile && refStatus !== "completed") {
        setRefStatus("uploading");
        setRefError(null);
        const rHandle = apiClient.uploadReferenceReel(pid, referenceFile, (pct) =>
          setRefProgress(pct)
        );
        activeUploadRef.current = rHandle;
        try {
          await rHandle.promise;
          setRefStatus("completed");
        } catch (err) {
          anyFailed = true;
          setRefStatus("failed");
          setRefError(
            err instanceof Error ? err.message : "Reference upload failed."
          );
        } finally {
          activeUploadRef.current = null;
        }
      }

      if (!anyFailed) {
        onCompleted(pid);
      } else {
        setGlobalError(
          "Some uploads failed or were cancelled. Click Retry on failed items or Continue to Studio anyway."
        );
      }
    } catch (err) {
      setGlobalError(
        err instanceof Error ? err.message : "Failed to initialize new reel project."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-[#111114] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-6 py-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-medium text-blue-400">
              <Sparkles className="h-3.5 w-3.5" />
              CREATE A NEW REEL · STAGE {stage} OF 3
            </div>
            <h2 className="mt-0.5 text-lg font-semibold text-zinc-100">
              {stage === 1 && "Stage 1 — Add Source Footage"}
              {stage === 2 && "Stage 2 — Add Reference Reel (Style Only)"}
              {stage === 3 && "Stage 3 — Creative Direction & Summary"}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Stepper Bar */}
        <div className="grid grid-cols-3 border-b border-zinc-800/80 bg-[#0c0c0f] text-[11px]">
          {[
            { num: 1 as const, label: "1. Source Videos" },
            { num: 2 as const, label: "2. Reference Reel" },
            { num: 3 as const, label: "3. Edit Brief & Launch" },
          ].map((s) => (
            <button
              key={s.num}
              type="button"
              onClick={() => !submitting && setStage(s.num)}
              className={`border-b-2 px-4 py-2.5 text-left font-medium transition-colors ${
                stage === s.num
                  ? "border-blue-500 text-zinc-100"
                  : "border-transparent text-zinc-500 hover:text-zinc-300"
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 overflow-y-auto p-6">
          {stage === 1 && (
            <div className="space-y-4">
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  addSourceFiles(e.dataTransfer.files);
                }}
                onClick={() => sourceInputRef.current?.click()}
                className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-zinc-700 bg-[#09090b] px-6 py-8 text-center transition-colors hover:border-blue-500/70"
              >
                <UploadCloud className="h-8 w-8 text-blue-400" />
                <p className="mt-2 text-sm font-medium text-zinc-100">
                  Drag &amp; drop multiple source videos, or click to select
                </p>
                <p className="mt-1 text-xs text-zinc-400">
                  MP4, MOV, WebM, MKV · Max 50 MB/file on Supabase Free tier · You can reorder or add more later
                </p>
                <input
                  ref={sourceInputRef}
                  type="file"
                  multiple
                  accept=".mp4,.mov,.webm,.mkv,video/*"
                  className="hidden"
                  onChange={(e) => {
                    addSourceFiles(e.target.files);
                    e.target.value = "";
                  }}
                />
              </div>

              {queuedVideos.length > 0 && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs text-zinc-400">
                    <span>{queuedVideos.length} source clip(s) queued</span>
                    <span>AI selects best moments regardless of upload order</span>
                  </div>
                  {queuedVideos.map((item, idx) => (
                    <div
                      key={item.id}
                      className="flex items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-[#09090b] px-3.5 py-2.5"
                    >
                      <div className="flex min-w-0 flex-1 items-center gap-3">
                        <Film className="h-4 w-4 shrink-0 text-blue-400" />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-xs font-medium text-zinc-100">
                              {item.file.name}
                            </span>
                            <span className="shrink-0 text-[10px] text-zinc-500">
                              {(item.file.size / (1024 * 1024)).toFixed(2)} MB
                            </span>
                          </div>
                          {item.status === "uploading" && (
                            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                              <div
                                className="h-full bg-blue-500 transition-all"
                                style={{ width: `${item.progress}%` }}
                              />
                            </div>
                          )}
                          {item.error && (
                            <p className="mt-1 text-[10px] text-red-400">{item.error}</p>
                          )}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1">
                        {item.status === "completed" && (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        )}
                        {item.status === "uploading" && (
                          <button
                            type="button"
                            onClick={cancelActiveUpload}
                            className="rounded px-2 py-1 text-[10px] text-amber-300 hover:bg-zinc-800"
                          >
                            Cancel
                          </button>
                        )}
                        {(item.status === "failed" || item.status === "cancelled") &&
                          createdProjectId && (
                            <button
                              type="button"
                              onClick={() => void runSingleUpload(createdProjectId, item)}
                              className="inline-flex items-center gap-1 rounded px-2 py-1 text-[10px] text-blue-400 hover:bg-zinc-800"
                            >
                              <RefreshCw className="h-3 w-3" /> Retry
                            </button>
                          )}
                        {!submitting && item.status === "queued" && (
                          <>
                            <button
                              type="button"
                              onClick={() => moveVideo(idx, -1)}
                              disabled={idx === 0}
                              className="rounded p-1 text-zinc-400 hover:bg-zinc-800 disabled:opacity-30"
                              title="Move up"
                            >
                              <ArrowUp className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => moveVideo(idx, 1)}
                              disabled={idx === queuedVideos.length - 1}
                              className="rounded p-1 text-zinc-400 hover:bg-zinc-800 disabled:opacity-30"
                              title="Move down"
                            >
                              <ArrowDown className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => removeVideo(item.id)}
                              className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-red-400"
                              title="Remove"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {stage === 2 && (
            <div className="space-y-4">
              <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-3.5 text-xs text-amber-200">
                <strong>ADD REFERENCE REEL (Optional Style Guide):</strong> ClipGemini
                analyses this reel for cut rhythm, camera motion, caption placement,
                and transition feel. Its footage and audio are <strong>never</strong>{" "}
                copied into your final video.
              </div>

              {!referenceFile ? (
                <div
                  onClick={() => refInputRef.current?.click()}
                  className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-zinc-700 bg-[#09090b] px-6 py-10 text-center hover:border-purple-500/70"
                >
                  <Clapperboard className="h-8 w-8 text-purple-400" />
                  <p className="mt-2 text-sm font-medium text-zinc-100">
                    Upload 1 Reference Reel (MP4 / MOV / WebM)
                  </p>
                  <p className="mt-1 text-xs text-zinc-400">
                    Or skip this step to let ClipGemini direct your reel independently
                  </p>
                </div>
              ) : (
                <div className="rounded-xl border border-zinc-800 bg-[#09090b] p-4">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="text-sm font-medium text-zinc-100">
                        {referenceFile.name}
                      </p>
                      <p className="mt-0.5 text-xs text-zinc-400">
                        {(referenceFile.size / (1024 * 1024)).toFixed(2)} MB · Style Reference Only
                      </p>
                    </div>
                    <div className="flex gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={submitting}
                        onClick={() => refInputRef.current?.click()}
                      >
                        Replace
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={submitting}
                        onClick={() => {
                          setReferenceFile(null);
                          setRefStatus("idle");
                        }}
                        className="text-red-400 hover:text-red-300"
                      >
                        Remove
                      </Button>
                    </div>
                  </div>
                  {refStatus === "uploading" && (
                    <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                      <div
                        className="h-full bg-purple-500"
                        style={{ width: `${refProgress}%` }}
                      />
                    </div>
                  )}
                  {refError && <p className="mt-2 text-xs text-red-400">{refError}</p>}
                </div>
              )}

              <input
                ref={refInputRef}
                type="file"
                accept=".mp4,.mov,.webm,.mkv,video/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) {
                    setReferenceFile(f);
                    setRefStatus("idle");
                  }
                  e.target.value = "";
                }}
              />
            </div>
          )}

          {stage === 3 && (
            <div className="space-y-4 text-xs">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block space-y-1">
                  <span className="text-zinc-400">Project Name</span>
                  <input
                    type="text"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  />
                </label>

                <label className="block space-y-1">
                  <span className="text-zinc-400">Creative Mode</span>
                  <select
                    value={creativeMode}
                    onChange={(e) => setCreativeMode(e.target.value as CreativeMode)}
                    className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  >
                    <option value="viral_reel">Viral Reel Director</option>
                    <option value="brand_promo">Brand Promo Director</option>
                  </select>
                </label>

                <label className="block space-y-1">
                  <span className="text-zinc-400">Target Duration</span>
                  <select
                    value={targetDuration}
                    onChange={(e) => setTargetDuration(e.target.value)}
                    className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  >
                    <option value="15">15 seconds</option>
                    <option value="30">30 seconds</option>
                    <option value="45">45 seconds</option>
                    <option value="60">60 seconds</option>
                  </select>
                </label>

                <label className="block space-y-1">
                  <span className="text-zinc-400">Aspect Ratio</span>
                  <select
                    value={aspectRatio}
                    onChange={(e) =>
                      setAspectRatio(e.target.value as "9:16" | "16:9" | "1:1")
                    }
                    className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  >
                    <option value="9:16">9:16 Vertical (Reels / Shorts)</option>
                    <option value="16:9">16:9 Landscape (YouTube)</option>
                    <option value="1:1">1:1 Square</option>
                  </select>
                </label>

                <label className="block space-y-1">
                  <span className="text-zinc-400">Editing Style</span>
                  <select
                    value={editingStyle}
                    onChange={(e) => setEditingStyle(e.target.value)}
                    className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  >
                    <option value="Viral social media">Viral Social Media</option>
                    <option value="Cinematic">Cinematic</option>
                    <option value="Travel montage">Travel Montage</option>
                    <option value="Documentary">Documentary</option>
                    <option value="Promotional">Promotional</option>
                  </select>
                </label>

                <label className="block space-y-1">
                  <span className="text-zinc-400">Platform</span>
                  <input
                    type="text"
                    value={platform}
                    onChange={(e) => setPlatform(e.target.value)}
                    className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  />
                </label>

                <label className="block space-y-1">
                  <span className="text-zinc-400">Caption Style &amp; Language</span>
                  <div className="flex gap-2">
                    <select
                      value={captionStyle}
                      onChange={(e) => setCaptionStyle(e.target.value)}
                      className="w-1/2 rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 py-2 text-zinc-100"
                    >
                      <option value="bold">Bold</option>
                      <option value="karaoke">Karaoke</option>
                      <option value="classic">Classic</option>
                      <option value="pop">Pop</option>
                      <option value="minimal">Minimal</option>
                      <option value="off">Off</option>
                    </select>
                    <select
                      value={language}
                      onChange={(e) => setLanguage(e.target.value)}
                      className="w-1/2 rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 py-2 text-zinc-100"
                    >
                      <option value="English">English</option>
                      <option value="Roman Hindi">Roman Hindi</option>
                      <option value="Hindi">Hindi</option>
                    </select>
                  </div>
                </label>
              </div>

              <label className="block space-y-1">
                <span className="text-zinc-400">Editing Instructions</span>
                <textarea
                  rows={3}
                  value={instructions}
                  onChange={(e) => setInstructions(e.target.value)}
                  className="w-full resize-none rounded-xl border border-zinc-800 bg-[#09090b] p-3 text-zinc-100"
                />
              </label>

              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-[#09090b] p-3">
                <label className="flex items-center gap-2 text-zinc-200">
                  <input
                    type="checkbox"
                    checked={allowStock}
                    onChange={(e) => setAllowStock(e.target.checked)}
                  />
                  Allow licensed stock B-roll discovery (Wikimedia / Pixabay / Pexels)
                </label>
                <span className="text-[11px] text-zinc-400">
                  {queuedVideos.length} video(s) ·{" "}
                  {referenceFile ? "1 style reference" : "no reference"}
                </span>
              </div>
            </div>
          )}

          {globalError && (
            <div className="mt-4 flex items-center justify-between gap-2 rounded-xl border border-red-900/60 bg-red-950/40 px-3.5 py-2.5 text-xs text-red-300">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{globalError}</span>
              </div>
              {createdProjectId && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => onCompleted(createdProjectId)}
                >
                  Open Studio Anyway
                </Button>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-zinc-800 px-6 py-3.5">
          <div>
            {stage > 1 && (
              <Button
                type="button"
                variant="ghost"
                disabled={submitting}
                onClick={() => setStage((stage - 1) as 1 | 2)}
              >
                <ArrowLeft className="h-3.5 w-3.5" /> Back
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2.5">
            <Button type="button" variant="ghost" onClick={onClose} disabled={submitting}>
              Cancel
            </Button>
            {stage < 3 ? (
              <Button type="button" onClick={() => setStage((stage + 1) as 2 | 3)}>
                Next Step <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            ) : (
              <Button
                type="button"
                disabled={submitting}
                onClick={() => void handleFinishAndLaunch()}
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Creating &amp; Uploading...
                  </>
                ) : (
                  <>
                    <Plus className="h-3.5 w-3.5" />
                    Create Reel &amp; Open Studio
                  </>
                )}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
