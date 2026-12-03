"use client";

import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Clapperboard,
  Download,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Play,
  Redo2,
  Save,
  Undo2,
  Wand2,
  WifiOff,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useStudioStore } from "@/stores/studio-store";
import type { AspectRatioOption } from "@/types/editing-plan";
import type { CreativeMode } from "@/types/creative-brief";

interface StudioToolbarProps {
  projectName: string;
  creativeMode?: CreativeMode;
  leftOpen: boolean;
  rightOpen: boolean;
  onToggleLeft: () => void;
  onToggleRight: () => void;
  onOpenCreativeBrief: () => void;
  onOpenAutoEdit: () => void;
  onOpenExport: () => void;
  onTogglePlay: () => void;
}

export function StudioToolbar({
  projectName,
  creativeMode = "viral_reel",
  leftOpen,
  rightOpen,
  onToggleLeft,
  onToggleRight,
  onOpenCreativeBrief,
  onOpenAutoEdit,
  onOpenExport,
  onTogglePlay,
}: StudioToolbarProps) {
  const {
    planDoc,
    activeVersion,
    undoStack,
    redoStack,
    saveStatus,
    saveError,
    dirty,
    undo,
    redo,
    setAspectRatio,
    commitSave,
  } = useStudioStore();

  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-zinc-800 bg-[#111114] px-3">
      {/* LEFT: Branding + Dashboard + Project */}
      <div className="flex min-w-0 items-center gap-2">
        <button
          type="button"
          onClick={onToggleLeft}
          title={leftOpen ? "Collapse Media Panel" : "Expand Media Panel"}
          className="rounded p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
        >
          {leftOpen ? (
            <PanelLeftClose className="h-4 w-4" />
          ) : (
            <PanelLeftOpen className="h-4 w-4" />
          )}
        </button>

        <Link
          href="/dashboard"
          title="Back to Dashboard"
          className="flex items-center gap-1 rounded px-2 py-1 text-xs text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span className="hidden md:inline">Dashboard</span>
        </Link>

        <span className="text-zinc-800">|</span>

        <div className="flex items-center gap-2">
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded border border-zinc-700 bg-zinc-900 text-blue-500">
            <Clapperboard className="h-3.5 w-3.5" />
          </div>
          <span className="hidden text-xs font-semibold tracking-tight text-zinc-100 sm:inline">
            ClipGemini
          </span>
        </div>

        <span className="text-zinc-700">/</span>
        <span className="max-w-[160px] truncate text-xs font-medium text-zinc-200">
          {projectName}
        </span>
        {activeVersion !== null && (
          <span className="rounded border border-zinc-800 bg-zinc-900 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
            v{activeVersion}
          </span>
        )}
      </div>

      {/* MIDDLE: Undo, Redo, Save Status */}
      <div className="flex items-center gap-1.5">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={undoStack.length === 0}
          onClick={undo}
          title="Undo (Ctrl+Z)"
          className="h-7 px-2 text-xs"
        >
          <Undo2 className="h-3.5 w-3.5" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={redoStack.length === 0}
          onClick={redo}
          title="Redo (Ctrl+Shift+Z)"
          className="h-7 px-2 text-xs"
        >
          <Redo2 className="h-3.5 w-3.5" />
        </Button>

        <span className="mx-1 text-zinc-800">|</span>

        <div className="flex items-center gap-2 px-1 text-[11px]">
          {saveStatus === "saving" && (
            <span className="flex items-center gap-1 text-blue-400">
              <Loader2 className="h-3 w-3 animate-spin" />
              <span className="hidden sm:inline">Saving changes...</span>
            </span>
          )}
          {saveStatus === "saved" && !dirty && (
            <span className="flex items-center gap-1 text-emerald-400">
              <CheckCircle2 className="h-3 w-3" />
              <span className="hidden sm:inline">All changes saved</span>
            </span>
          )}
          {saveStatus === "idle" && dirty && (
            <span className="text-zinc-400">Unsaved changes</span>
          )}
          {saveStatus === "offline" && (
            <button
              type="button"
              onClick={() => void commitSave("Retry save")}
              title={saveError ?? "Backend unavailable"}
              className="flex items-center gap-1 rounded border border-amber-800/60 bg-amber-950/40 px-2 py-0.5 text-amber-300 hover:bg-amber-950/70"
            >
              <WifiOff className="h-3 w-3" />
              <span>Offline · Retry</span>
            </button>
          )}
          {saveStatus === "error" && (
            <button
              type="button"
              onClick={() => void commitSave("Retry save")}
              title={saveError ?? "Save failed"}
              className="flex items-center gap-1 rounded border border-red-800/60 bg-red-950/40 px-2 py-0.5 text-red-300 hover:bg-red-950/70"
            >
              <AlertCircle className="h-3 w-3" />
              <span>Save failed · Retry</span>
            </button>
          )}
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => void commitSave("Manual save")}
          className="h-7 px-2.5 text-xs"
        >
          <Save className="h-3 w-3" />
          <span className="hidden lg:inline">Save</span>
        </Button>
      </div>

      {/* RIGHT: Aspect Ratio, Preview, Export, Copilot Toggle */}
      <div className="flex items-center gap-1.5">
        <select
          aria-label="Aspect ratio"
          value={planDoc.aspect_ratio}
          onChange={(e) => setAspectRatio(e.target.value as AspectRatioOption)}
          className="h-7 rounded border border-zinc-800 bg-[#09090b] px-2 text-xs text-zinc-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="9:16">9:16 Vertical</option>
          <option value="16:9">16:9 Landscape</option>
          <option value="1:1">1:1 Square</option>
        </select>

        <button
          type="button"
          onClick={onOpenCreativeBrief}
          title="Edit Creative Mode & Brief"
          className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
            creativeMode === "brand_promo"
              ? "border-purple-500/40 bg-purple-500/15 text-purple-300 hover:bg-purple-500/25"
              : "border-blue-500/40 bg-blue-500/15 text-blue-300 hover:bg-blue-500/25"
          }`}
        >
          {creativeMode === "brand_promo" ? "Brand Promo" : "Viral Reel"}
        </button>

        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={onOpenAutoEdit}
          className="h-7 border border-blue-500/40 bg-blue-600/15 px-2.5 text-xs text-blue-300 hover:bg-blue-600/25"
        >
          <Wand2 className="h-3 w-3" />
          <span className="hidden sm:inline">AI Auto Edit</span>
        </Button>

        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={onTogglePlay}
          className="h-7 px-2.5 text-xs"
        >
          <Play className="h-3 w-3" />
          <span className="hidden sm:inline">Preview</span>
        </Button>

        <Button
          type="button"
          size="sm"
          onClick={onOpenExport}
          className="h-7 px-3 text-xs"
        >
          <Download className="h-3 w-3" />
          Export
        </Button>

        <button
          type="button"
          onClick={onToggleRight}
          title={rightOpen ? "Collapse Copilot" : "Expand Copilot"}
          className="rounded p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
        >
          {rightOpen ? (
            <PanelRightClose className="h-4 w-4" />
          ) : (
            <PanelRightOpen className="h-4 w-4" />
          )}
        </button>
      </div>
    </header>
  );
}
