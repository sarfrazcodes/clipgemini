"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ArrowRight,
  Clapperboard,
  Megaphone,
  Plus,
  RefreshCw,
} from "lucide-react";
import { Sidebar } from "@/components/dashboard/sidebar";
import { EmptyProjects } from "@/components/dashboard/empty-projects";
import { RecentProjects } from "@/components/dashboard/recent-projects";
import { CreateProjectModal } from "@/components/dashboard/create-project-modal";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { CreativeMode } from "@/types/creative-brief";
import type { Project, ProjectCreateInput } from "@/types/project";
import type { StorageHealthRead } from "@/types/cloud-ai";

export default function DashboardPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);
  const [storageHealth, setStorageHealth] = useState<StorageHealthRead | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [selectedMode, setSelectedMode] = useState<CreativeMode>("viral_reel");
  const [logoMissing, setLogoMissing] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchDashboardData = useCallback(async () => {
    try {
      const [health, storage, data] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getStorageHealth().catch(() => null),
        apiClient.listProjects(),
      ]);
      setApiHealthy(health.status === "healthy");
      setStorageHealth(storage);
      setProjects(data);
      setErrorMessage(null);
    } catch (err) {
      setApiHealthy(false);
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Failed to load projects from the backend."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      if (active) {
        await fetchDashboardData();
      }
    })();
    return () => {
      active = false;
    };
  }, [fetchDashboardData]);

  function handleRetry() {
    setLoading(true);
    setErrorMessage(null);
    void fetchDashboardData();
  }

  async function handleCreateProject(
    input: ProjectCreateInput,
    mode: CreativeMode
  ) {
    const created = await apiClient.createProject(input);
    await apiClient.updateCreativeMode(created.id, mode);
    setProjects((prev) => [created, ...prev]);
    setErrorMessage(null);
    router.push(`/projects/${created.id}/studio`);
  }

  function openCreateWithMode(mode: CreativeMode) {
    setSelectedMode(mode);
    setModalOpen(true);
  }

  async function handleRenameProject(projectId: string, newName: string) {
    const updated = await apiClient.updateProject(projectId, { name: newName });
    setProjects((prev) =>
      prev.map((item) => (item.id === projectId ? updated : item))
    );
  }

  async function handleDeleteProject(projectId: string) {
    await apiClient.deleteProject(projectId);
    setProjects((prev) => prev.filter((item) => item.id !== projectId));
  }

  return (
    <div className="flex min-h-screen overflow-x-hidden bg-[#09090b] text-zinc-100">
      <Sidebar
        onCreateProject={() => setModalOpen(true)}
        apiHealthy={apiHealthy}
      />

      <main className="min-w-0 flex-1 overflow-y-auto">
        <header className="flex h-14 items-center justify-between gap-4 border-b border-zinc-800 px-6 lg:px-8">
          <h1 className="text-sm font-medium text-zinc-200">Dashboard</h1>
          <div className="flex items-center gap-3">
            {storageHealth && (
              <span
                className={`rounded-full border px-2.5 py-1 text-[11px] ${
                  storageHealth.approaching_limit
                    ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
                    : "border-zinc-800 bg-zinc-900/70 text-zinc-400"
                }`}
              >
                {storageHealth.storage_backend.toUpperCase()} ·{" "}
                {storageHealth.used_storage_mb} / {storageHealth.max_total_storage_mb} MB
              </span>
            )}
            <Button size="sm" onClick={() => setModalOpen(true)}>
              <Plus className="h-3.5 w-3.5" />
              Create Project
            </Button>
          </div>
        </header>

        <div className="mx-auto max-w-5xl px-6 py-8 lg:px-8">
          {/* Brand Hero (prominent when empty, compact when projects exist) */}
          <section
            className={`mb-8 rounded-2xl border border-zinc-800/90 bg-gradient-to-br from-[#0b1120] via-[#0e1222] to-[#111118] shadow-xl ${
              projects.length === 0 ? "px-8 py-10 text-center" : "px-6 py-6"
            }`}
          >
            <div
              className={`flex flex-col gap-4 ${
                projects.length === 0
                  ? "items-center"
                  : "sm:flex-row sm:items-center sm:justify-between"
              }`}
            >
              <div
                className={`flex flex-col gap-2 ${
                  projects.length === 0 ? "items-center" : "items-start"
                }`}
              >
                {!logoMissing ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src="/branding/2.png"
                    alt="ClipGemini"
                    onError={() => setLogoMissing(true)}
                    className={`w-auto object-contain ${
                      projects.length === 0 ? "h-16 sm:h-20" : "h-10 sm:h-12"
                    }`}
                  />
                ) : (
                  <div className="flex items-center gap-2.5">
                    <span className="text-2xl font-bold tracking-tight text-white">
                      ClipGemini
                    </span>
                    <span className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
                      Supply frontend/public/branding/clipgemini-logo.webp
                    </span>
                  </div>
                )}
                <p className="text-xs font-semibold tracking-wider text-blue-400 uppercase">
                  AI-powered reel editing
                </p>
                <p className="max-w-xl text-sm text-zinc-400">
                  Direct Brand Promos and beat-synced Viral Reels with persistent
                  creative memory, shared timeline control, and FFmpeg rendering.
                </p>
              </div>

              <Button
                size="sm"
                onClick={() => openCreateWithMode("viral_reel")}
                className="shrink-0 bg-blue-600 text-white hover:bg-blue-500"
              >
                <Plus className="h-4 w-4" />
                Create New Project
              </Button>
            </div>

            {/* Dual Creative Mode Cards */}
            <div className="mt-6 grid gap-4 text-left sm:grid-cols-2">
              <button
                type="button"
                onClick={() => openCreateWithMode("brand_promo")}
                className="group flex flex-col justify-between rounded-xl border border-purple-500/30 bg-[#0d101c]/90 p-5 transition hover:border-purple-400/70 hover:bg-[#121628]"
              >
                <div>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-purple-500/15 text-purple-400">
                        <Megaphone className="h-4 w-4" />
                      </div>
                      <span className="text-sm font-semibold text-zinc-100">
                        BRAND PROMO
                      </span>
                    </div>
                    <ArrowRight className="h-4 w-4 text-zinc-500 transition group-hover:translate-x-0.5 group-hover:text-purple-400" />
                  </div>
                  <p className="mt-2.5 text-xs leading-relaxed text-zinc-400">
                    Turn product imagery, screenshots, demos and voiceovers into
                    polished promotional videos.
                  </p>
                </div>
              </button>

              <button
                type="button"
                onClick={() => openCreateWithMode("viral_reel")}
                className="group flex flex-col justify-between rounded-xl border border-blue-500/30 bg-[#0d101c]/90 p-5 transition hover:border-blue-400/70 hover:bg-[#121628]"
              >
                <div>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-500/15 text-blue-400">
                        <Clapperboard className="h-4 w-4" />
                      </div>
                      <span className="text-sm font-semibold text-zinc-100">
                        VIRAL REEL
                      </span>
                    </div>
                    <ArrowRight className="h-4 w-4 text-zinc-500 transition group-hover:translate-x-0.5 group-hover:text-blue-400" />
                  </div>
                  <p className="mt-2.5 text-xs leading-relaxed text-zinc-400">
                    Turn dialogue, raw footage, images and music into cinematic,
                    beat-synchronized edits.
                  </p>
                </div>
              </button>
            </div>
          </section>

          {errorMessage && (
            <div className="mb-6 flex items-center justify-between gap-4 rounded-lg border border-red-900/60 bg-red-950/40 px-4 py-3 text-sm text-red-200">
              <div className="flex items-center gap-2.5">
                <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
                <span>{errorMessage}</span>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={handleRetry}
                className="shrink-0 border-red-900/60 text-red-200 hover:bg-red-950/70"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Retry
              </Button>
            </div>
          )}

          <section>
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold text-zinc-100">
                Recent Projects
              </h2>
              <span className="text-xs text-zinc-500">
                {projects.length} {projects.length === 1 ? "project" : "projects"}
              </span>
            </div>

            {loading ? (
              <div className="rounded-lg border border-zinc-800 bg-[#111114] p-8 text-sm text-zinc-400">
                Loading projects...
              </div>
            ) : projects.length === 0 && !errorMessage ? (
              <EmptyProjects onCreateProject={() => setModalOpen(true)} />
            ) : (
              <RecentProjects
                projects={projects}
                onRename={handleRenameProject}
                onDelete={handleDeleteProject}
              />
            )}
          </section>
        </div>
      </main>

      <CreateProjectModal
        key={selectedMode}
        open={modalOpen}
        initialMode={selectedMode}
        onClose={() => setModalOpen(false)}
        onCreate={handleCreateProject}
      />
    </div>
  );
}
