import { ProjectCard } from "@/components/dashboard/project-card";
import type { Project } from "@/types/project";

interface RecentProjectsProps {
  projects: Project[];
  onRename: (projectId: string, newName: string) => Promise<void>;
  onDelete: (projectId: string) => Promise<void>;
}

export function RecentProjects({
  projects,
  onRename,
  onDelete,
}: RecentProjectsProps) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {projects.map((project) => (
        <ProjectCard
          key={project.id}
          project={project}
          onRename={onRename}
          onDelete={onDelete}
        />
      ))}
    </div>
  );
}
