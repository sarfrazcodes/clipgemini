"use client";

import { useState } from "react";
import { Clapperboard, Megaphone, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { CreativeMode } from "@/types/creative-brief";
import type { ProjectCreateInput } from "@/types/project";

interface CreateProjectModalProps {
  open: boolean;
  initialMode?: CreativeMode;
  onClose: () => void;
  onCreate: (input: ProjectCreateInput, mode: CreativeMode) => Promise<void>;
}

export function CreateProjectModal({
  open,
  initialMode = "viral_reel",
  onClose,
  onCreate,
}: CreateProjectModalProps) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creativeMode, setCreativeMode] = useState<CreativeMode>(initialMode);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Project name cannot be empty.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await onCreate(
        {
          name: trimmedName,
          description: description.trim() || null,
        },
        creativeMode
      );
      setName("");
      setDescription("");
      onClose();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to create project."
      );
    } finally {
      setSubmitting(false);
    }
  }

  function handleClose() {
    if (submitting) return;
    setError(null);
    onClose();
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="create-project-title"
    >
      <div className="w-full max-w-md rounded-lg border border-zinc-800 bg-[#111114] p-6 shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 pb-4">
          <h2
            id="create-project-title"
            className="text-base font-semibold text-zinc-100"
          >
            Create Project
          </h2>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Close modal"
            className="rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div>
            <span className="mb-1.5 block text-xs font-medium text-zinc-300">
              Creative Mode
            </span>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setCreativeMode("brand_promo")}
                className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-left text-xs transition ${
                  creativeMode === "brand_promo"
                    ? "border-purple-500 bg-purple-500/15 text-zinc-100"
                    : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
                }`}
              >
                <Megaphone className="h-4 w-4 shrink-0 text-purple-400" />
                <div>
                  <div className="font-semibold">Brand Promo</div>
                  <div className="text-[10px] text-zinc-400">Product & demos</div>
                </div>
              </button>
              <button
                type="button"
                onClick={() => setCreativeMode("viral_reel")}
                className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-left text-xs transition ${
                  creativeMode === "viral_reel"
                    ? "border-blue-500 bg-blue-500/15 text-zinc-100"
                    : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
                }`}
              >
                <Clapperboard className="h-4 w-4 shrink-0 text-blue-400" />
                <div>
                  <div className="font-semibold">Viral Reel</div>
                  <div className="text-[10px] text-zinc-400">Beat-synced edits</div>
                </div>
              </button>
            </div>
          </div>

          <div>
            <label
              htmlFor="project-name"
              className="mb-1.5 block text-xs font-medium text-zinc-300"
            >
              Project Name
            </label>
            <input
              id="project-name"
              type="text"
              autoFocus
              required
              maxLength={200}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Product Launch Teaser"
              className="w-full rounded-md border border-zinc-800 bg-[#09090b] px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-blue-500 focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="project-description"
              className="mb-1.5 block text-xs font-medium text-zinc-300"
            >
              Description (optional)
            </label>
            <textarea
              id="project-description"
              rows={3}
              maxLength={2000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Describe the video goal, pacing, or target audience"
              className="w-full resize-none rounded-md border border-zinc-800 bg-[#09090b] px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-blue-500 focus:outline-none"
            />
          </div>

          {error && (
            <div className="rounded-md border border-red-900/60 bg-red-950/50 px-3 py-2 text-xs text-red-300">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleClose}
              disabled={submitting}
            >
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={submitting}>
              {submitting ? "Creating..." : "Create"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
