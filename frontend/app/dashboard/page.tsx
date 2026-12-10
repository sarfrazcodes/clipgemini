"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ArrowRight,
  Clapperboard,
  Database,
  FileAudio,
  HardDrive,
  Image as ImageIcon,
  Megaphone,
  Plus,
  RefreshCw,
  Sparkles,
  UploadCloud,
  Wand2,
  X,
} from "lucide-react";
import { Sidebar, type DashboardTab } from "@/components/dashboard/sidebar";
import { EmptyProjects } from "@/components/dashboard/empty-projects";
import { RecentProjects } from "@/components/dashboard/recent-projects";
import { CreateProjectModal } from "@/components/dashboard/create-project-modal";
import { CreateReelWizard } from "@/components/dashboard/create-reel-wizard";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { CreativeMode } from "@/types/creative-brief";
import type { MediaAsset } from "@/types/media";
import type { Project, ProjectCreateInput } from "@/types/project";
import type { StorageHealthRead } from "@/types/cloud-ai";

interface GlobalMediaItem {
  project: Project;
  asset: MediaAsset;
}

export default function DashboardPage() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<DashboardTab>("projects");
  const [projects, setProjects] = useState<Project[]>([]);
  const [globalMedia, setGlobalMedia] = useState<GlobalMediaItem[]>([]);
  const [mediaLoading, setMediaLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);
  const [storageHealth, setStorageHealth] = useState<StorageHealthRead | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [welcomeOpen, setWelcomeOpen] = useState(() => {
    try {
      return (
        typeof window !== "undefined" &&
        window.localStorage.getItem("clipgemini_welcome_seen") !== "1"
      );
    } catch {
      return false;
    }
  });
  const [selectedMode, setSelectedMode] = useState<CreativeMode>("viral_reel");
  const [logoMissing, setLogoMissing] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  function dismissWelcome(openCreate = false) {
    setWelcomeOpen(false);
    try {
      window.localStorage.setItem("clipgemini_welcome_seen", "1");
    } catch {
      // ignore
    }
    if (openCreate) {
      setModalOpen(true);
    }
  }

  const loadAllMedia = useCallback(async (projectList: Project[]) => {
    if (projectList.length === 0) {
      setGlobalMedia([]);
      return;
    }
    setMediaLoading(true);
    try {
      const results = await Promise.all(
        projectList.map(async (p) => {
          const assets = await apiClient.listProjectAssets(p.id).catch(() => []);
          return assets.map((asset) => ({ project: p, asset }));
        })
      );
      setGlobalMedia(results.flat());
    } finally {
      setMediaLoading(false);
    }
  }, []);

  function handleSelectTab(tab: DashboardTab) {
    setActiveTab(tab);
    if (tab === "media") {
      void loadAllMedia(projects);
    }
  }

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
        activeTab={activeTab}
        onSelectTab={handleSelectTab}
        onCreateProject={() => setModalOpen(true)}
        apiHealthy={apiHealthy}
      />

      <main className="min-w-0 flex-1 overflow-y-auto">
        <header className="flex h-14 items-center justify-between gap-4 border-b border-zinc-800 px-6 lg:px-8">
          <h1 className="text-sm font-medium text-zinc-200">
            {activeTab === "projects" && "Dashboard"}
            {activeTab === "media" && "Media Assets"}
            {activeTab === "settings" && "Settings"}
          </h1>
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setWelcomeOpen(true)}
              className="text-xs text-zinc-400 hover:text-zinc-100"
            >
              <Sparkles className="h-3.5 w-3.5 text-blue-400" />
              Guide
            </Button>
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

              <div className="flex shrink-0 items-center gap-2">
                <Button
                  size="sm"
                  onClick={() => setWizardOpen(true)}
                  className="bg-blue-600 text-white hover:bg-blue-500"
                >
                  <Wand2 className="h-4 w-4" />
                  Create New Reel
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => openCreateWithMode("viral_reel")}
                >
                  <Plus className="h-4 w-4" />
                  Quick Project
                </Button>
              </div>
            </div>

            {/* Three Creative Launch Cards */}
            <div className="mt-6 grid gap-4 text-left sm:grid-cols-3">
              <button
                type="button"
                onClick={() => setWizardOpen(true)}
                className="group flex flex-col justify-between rounded-xl border border-emerald-500/35 bg-[#0d101c]/90 p-5 transition hover:border-emerald-400/70 hover:bg-[#121628]"
              >
                <div>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400">
                        <Wand2 className="h-4 w-4" />
                      </div>
                      <span className="text-sm font-semibold text-zinc-100">
                        CREATE NEW REEL
                      </span>
                    </div>
                    <ArrowRight className="h-4 w-4 text-zinc-500 transition group-hover:translate-x-0.5 group-hover:text-emerald-400" />
                  </div>
                  <p className="mt-2.5 text-xs leading-relaxed text-zinc-400">
                    3-step guided wizard: multi-video upload, reference reel style analysis, and stock discovery.
                  </p>
                </div>
              </button>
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

          {activeTab === "media" ? (
            <section className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold text-zinc-100">
                    All Project Media Assets
                  </h2>
                  <p className="text-xs text-zinc-400">
                    Videos, images, and audio uploaded across your projects.
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => void loadAllMedia(projects)}
                  disabled={mediaLoading}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${mediaLoading ? "animate-spin" : ""}`} />
                  Refresh
                </Button>
              </div>
              {mediaLoading ? (
                <div className="rounded-xl border border-zinc-800 bg-[#111114] p-8 text-sm text-zinc-400">
                  Loading media assets...
                </div>
              ) : globalMedia.length === 0 ? (
                <div className="rounded-xl border border-zinc-800 bg-[#111114] p-10 text-center">
                  <HardDrive className="mx-auto h-8 w-8 text-zinc-500" />
                  <p className="mt-3 text-sm font-medium text-zinc-200">
                    No media assets uploaded yet
                  </p>
                  <p className="mt-1 text-xs text-zinc-400">
                    Create or open a project to upload videos, images, or audio.
                  </p>
                </div>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {globalMedia.map(({ project, asset }) => {
                    const isAudio = asset.content_type.startsWith("audio/");
                    const isImage = asset.content_type.startsWith("image/");
                    return (
                      <div
                        key={asset.id}
                        className="flex flex-col justify-between rounded-xl border border-zinc-800 bg-[#111114] p-3.5"
                      >
                        <div className="flex items-start gap-3">
                          <div className="flex h-12 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950">
                            {isAudio ? (
                              <FileAudio className="h-5 w-5 text-emerald-400" />
                            ) : isImage ? (
                              <ImageIcon className="h-5 w-5 text-purple-400" />
                            ) : (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img
                                src={apiClient.getAssetThumbnailUrl(asset.id)}
                                alt={asset.original_filename}
                                className="h-full w-full object-cover"
                              />
                            )}
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium text-zinc-100">
                              {asset.original_filename}
                            </p>
                            <p className="mt-0.5 truncate text-[11px] text-zinc-500">
                              Project: {project.name}
                            </p>
                            <div className="mt-1.5 flex flex-wrap gap-1.5 text-[10px] text-zinc-400">
                              <span className="rounded bg-zinc-800 px-1.5 py-0.5">
                                {asset.asset_role || "other"}
                              </span>
                              <span>
                                {(asset.file_size_bytes / (1024 * 1024)).toFixed(2)} MB
                              </span>
                              {asset.duration_seconds != null && (
                                <span>{asset.duration_seconds.toFixed(1)}s</span>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="mt-3 flex justify-end border-t border-zinc-800/70 pt-2.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => router.push(`/projects/${project.id}/studio`)}
                            className="h-7 text-xs"
                          >
                            Open in Studio
                            <ArrowRight className="h-3 w-3" />
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          ) : activeTab === "settings" ? (
            <section className="space-y-4">
              <div className="rounded-xl border border-zinc-800 bg-[#111114] p-6">
                <div className="flex items-center gap-2.5">
                  <Database className="h-5 w-5 text-blue-400" />
                  <h2 className="text-base font-semibold text-zinc-100">
                    Cloud Storage & Backend Settings
                  </h2>
                </div>
                <p className="mt-1 text-xs text-zinc-400">
                  Live connection and Free-tier quota status reported by the ClipGemini backend.
                </p>

                <div className="mt-5 grid gap-3 sm:grid-cols-2">
                  <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-3.5">
                    <div className="text-[11px] text-zinc-500">Backend Status</div>
                    <div className="mt-1 text-sm font-medium text-zinc-100">
                      {apiHealthy ? "Connected & Healthy" : "Offline / Unreachable"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-3.5">
                    <div className="text-[11px] text-zinc-500">Database & Storage</div>
                    <div className="mt-1 text-sm font-medium text-zinc-100">
                      {storageHealth
                        ? `${storageHealth.database_dialect.toUpperCase()} + ${storageHealth.storage_backend.toUpperCase()}`
                        : "Checking..."}
                    </div>
                  </div>
                  <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-3.5">
                    <div className="text-[11px] text-zinc-500">Storage Used</div>
                    <div className="mt-1 text-sm font-medium text-zinc-100">
                      {storageHealth
                        ? `${storageHealth.used_storage_mb} MB / ${storageHealth.max_total_storage_mb} MB (${storageHealth.usage_percent}%)`
                        : "—"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-zinc-800 bg-[#09090b] p-3.5">
                    <div className="text-[11px] text-zinc-500">Max Single File Upload</div>
                    <div className="mt-1 text-sm font-medium text-zinc-100">
                      {storageHealth ? `${storageHealth.max_single_file_mb} MB` : "50 MB"}
                    </div>
                  </div>
                </div>

                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-zinc-800 pt-4">
                  <p className="text-xs text-zinc-400">
                    Need a quick refresher on creating projects and prompting Gemini Copilot?
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setWelcomeOpen(true)}
                  >
                    <Sparkles className="h-3.5 w-3.5 text-blue-400" />
                    Show Quick-Start Guide
                  </Button>
                </div>
              </div>
            </section>
          ) : (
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
          )}
        </div>
      </main>

      <CreateProjectModal
        key={selectedMode}
        open={modalOpen}
        initialMode={selectedMode}
        onClose={() => setModalOpen(false)}
        onCreate={handleCreateProject}
      />

      <CreateReelWizard
        open={wizardOpen}
        onClose={() => setWizardOpen(false)}
        onCompleted={(projectId) => {
          setWizardOpen(false);
          router.push(`/projects/${projectId}/studio`);
        }}
      />

      {welcomeOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="relative w-full max-w-lg rounded-2xl border border-zinc-800 bg-[#111114] p-6 shadow-2xl">
            <button
              type="button"
              onClick={() => dismissWelcome(false)}
              className="absolute right-4 top-4 rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              aria-label="Close welcome guide"
            >
              <X className="h-4 w-4" />
            </button>

            <div className="inline-flex items-center gap-2 rounded-full border border-blue-500/30 bg-blue-500/10 px-3 py-1 text-[11px] font-medium text-blue-300">
              <Sparkles className="h-3.5 w-3.5" />
              Welcome to ClipGemini Studio
            </div>

            <h2 className="mt-3 text-xl font-semibold text-zinc-50">
              Create your first AI-directed video in 3 steps
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
              ClipGemini combines conversational AI direction with full traditional timeline editing.
            </p>

            <div className="mt-5 space-y-3">
              <div className="flex items-start gap-3 rounded-xl border border-zinc-800/80 bg-[#09090b] p-3.5">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-xs font-bold text-white">
                  1
                </span>
                <div>
                  <div className="text-xs font-semibold text-zinc-100">
                    Create a New Project
                  </div>
                  <p className="mt-0.5 text-[11px] text-zinc-400">
                    Pick <strong>Viral Reel</strong> (dialogue + beat-synced edits) or{" "}
                    <strong>Brand Promo</strong> (product shots + voiceover).
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-xl border border-zinc-800/80 bg-[#09090b] p-3.5">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-purple-600 text-xs font-bold text-white">
                  2
                </span>
                <div>
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-100">
                    <UploadCloud className="h-3.5 w-3.5 text-purple-400" />
                    Upload Videos, Images & Audio (Left Panel)
                  </div>
                  <p className="mt-0.5 text-[11px] text-zinc-400">
                    Add raw clips, product screenshots, logos, or background music in the Media Library.
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-xl border border-zinc-800/80 bg-[#09090b] p-3.5">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-xs font-bold text-white">
                  3
                </span>
                <div>
                  <div className="text-xs font-semibold text-zinc-100">
                    Prompt ClipGemini Copilot (Right Panel) & Fine-Tune
                  </div>
                  <p className="mt-0.5 text-[11px] text-zinc-400">
                    Describe the edit in the right-side Copilot chat, adjust trims/speed/transitions on the bottom timeline, and export MP4.
                  </p>
                </div>
              </div>
            </div>

            <div className="mt-6 flex items-center justify-end gap-2.5">
              <Button variant="ghost" size="sm" onClick={() => dismissWelcome(false)}>
                Explore Dashboard
              </Button>
              <Button size="sm" onClick={() => dismissWelcome(true)}>
                <Plus className="h-3.5 w-3.5" />
                Create Your New Project
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
