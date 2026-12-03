"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Calendar,
  Check,
  ExternalLink,
  Folder,
  Pencil,
  Trash2,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Project } from "@/types/project";

interface ProjectCardProps {
  project: Project;
  onRename: (projectId: string, newName: string) => Promise<void>;
  onDelete: (projectId: string) => Promise<void>;
}

const statusVariantMap: Record<
  Project["status"],
  "default" | "success" | "muted"
> = {
  draft: "muted",
  processing: "default",
  completed: "success",
};

export function ProjectCard({ project, onRename, onDelete }: ProjectCardProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [draftName, setDraftName] = useState(project.name);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [cardError, setCardError] = useState<string | null>(null);

  async function handleSaveRename() {
    const trimmed = draftName.trim();
    if (!trimmed) {
      setCardError("Project name cannot be empty.");
      return;
    }
    if (trimmed === project.name) {
      setIsEditing(false);
      setCardError(null);
      return;
    }

    setBusy(true);
    setCardError(null);
    try {
      await onRename(project.id, trimmed);
      setIsEditing(false);
    } catch (err) {
      setCardError(
        err instanceof Error ? err.message : "Failed to rename project."
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmDelete() {
    setBusy(true);
    setCardError(null);
    try {
      await onDelete(project.id);
    } catch (err) {
      setCardError(
        err instanceof Error ? err.message : "Failed to delete project."
      );
      setConfirmingDelete(false);
      setBusy(false);
    }
  }

  return (
    <article className="flex min-w-0 flex-col justify-between overflow-hidden rounded-xl border border-zinc-800 bg-[#111114] p-5 transition-colors hover:border-zinc-700">
      <div>
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-zinc-800 bg-zinc-900 text-zinc-300">
              <Folder className="h-4 w-4" />
            </div>

            {isEditing ? (
              <div className="flex min-w-0 flex-1 items-center gap-1.5">
                <input
                  type="text"
                  value={draftName}
                  autoFocus
                  maxLength={200}
                  disabled={busy}
                  onChange={(e) => setDraftName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") handleSaveRename();
                    if (e.key === "Escape") {
                      setIsEditing(false);
                      setDraftName(project.name);
                      setCardError(null);
                    }
                  }}
                  className="w-full rounded border border-zinc-700 bg-[#09090b] px-2 py-1 text-sm text-zinc-100 focus:border-blue-500 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleSaveRename}
                  disabled={busy}
                  aria-label="Save project name"
                  className="rounded p-1 text-emerald-400 hover:bg-zinc-800"
                >
                  <Check className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setIsEditing(false);
                    setDraftName(project.name);
                    setCardError(null);
                  }}
                  disabled={busy}
                  aria-label="Cancel rename"
                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <h3 className="truncate text-sm font-medium text-zinc-100">
                {project.name}
              </h3>
            )}
          </div>

          <Badge variant={statusVariantMap[project.status]}>
            {project.status}
          </Badge>
        </div>

        {project.description && (
          <p className="mt-3 line-clamp-2 text-xs leading-relaxed text-zinc-400">
            {project.description}
          </p>
        )}

        {cardError && (
          <p className="mt-3 text-xs text-red-400">{cardError}</p>
        )}
      </div>

      <div className="mt-5 space-y-3 border-t border-zinc-800/80 pt-3">
        <div className="flex items-center gap-1.5 text-xs text-zinc-500">
          <Calendar className="h-3.5 w-3.5" />
          <span>
            Created {new Date(project.created_at).toLocaleDateString()}
          </span>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <Link href={`/projects/${project.id}/studio`}>
              <Button variant="default" size="sm" className="h-8 px-2.5 text-xs">
                <ExternalLink className="h-3.5 w-3.5" />
                Open Studio
              </Button>
            </Link>
            <Link href={`/projects/${project.id}`}>
              <Button variant="ghost" size="sm" className="h-8 px-2.5 text-xs">
                Workspace
              </Button>
            </Link>
          </div>

          <div className="flex items-center gap-1">
            {!confirmingDelete ? (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy || isEditing}
                  onClick={() => {
                    setDraftName(project.name);
                    setIsEditing(true);
                    setCardError(null);
                  }}
                  title="Rename project"
                  className="h-8 px-2 text-xs"
                >
                  <Pencil className="h-3.5 w-3.5" />
                  <span className="sr-only sm:not-sr-only">Rename</span>
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => {
                    setConfirmingDelete(true);
                    setCardError(null);
                  }}
                  title="Delete project"
                  className="h-8 px-2 text-xs text-zinc-400 hover:text-red-400"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span className="sr-only sm:not-sr-only">Delete</span>
                </Button>
              </>
            ) : (
              <div className="flex items-center gap-1.5">
                <span className="text-xs text-red-400">Delete?</span>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={handleConfirmDelete}
                  className="border-red-900/70 text-red-400 hover:bg-red-950/60"
                >
                  Confirm
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => setConfirmingDelete(false)}
                >
                  Cancel
                </Button>
              </div>
            )}
          </div>
        </div>
      </div>
    </article>
  );
}
