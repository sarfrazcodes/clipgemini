import { Film, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";

interface EmptyProjectsProps {
  onCreateProject: () => void;
}

export function EmptyProjects({ onCreateProject }: EmptyProjectsProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-zinc-800 bg-[#111114] px-6 py-16 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-900 text-zinc-400">
        <Film className="h-6 w-6" />
      </div>
      <h3 className="mt-4 text-base font-medium text-zinc-100">
        No video projects yet
      </h3>
      <p className="mt-1.5 max-w-sm text-sm text-zinc-400">
        Create your first project to organize raw clips, generate editing plans,
        and render exports.
      </p>
      <Button onClick={onCreateProject} className="mt-6">
        <Plus className="h-4 w-4" />
        Create Project
      </Button>
    </div>
  );
}
