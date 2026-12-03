"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Plus, RefreshCw } from "lucide-react";
import { Sidebar } from "@/components/dashboard/sidebar";
import { EmptyProjects } from "@/components/dashboard/empty-projects";
import { RecentProjects } from "@/components/dashboard/recent-projects";
import { CreateProjectModal } from "@/components/dashboard/create-project-modal";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { Project, ProjectCreateInput } from "@/types/project";

export default function DashboardPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchDashboardData = useCallback(async () => {
    try {
      const health = await apiClient.getHealth();
      setApiHealthy(health.status === "healthy");
      const data = await apiClient.listProjects();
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

  async function handleCreateProject(input: ProjectCreateInput) {
    const created = await apiClient.createProject(input);
    setProjects((prev) => [created, ...prev]);
    setErrorMessage(null);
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
          <Button size="sm" onClick={() => setModalOpen(true)}>
            <Plus className="h-3.5 w-3.5" />
            Create Project
          </Button>
        </header>

        <div className="mx-auto max-w-5xl px-8 py-8">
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
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onCreate={handleCreateProject}
      />
    </div>
  );
}
