"use client";

import Link from "next/link";
import {
  Clapperboard,
  FolderKanban,
  HardDrive,
  Home,
  Plus,
  Settings,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

interface SidebarProps {
  onCreateProject: () => void;
  apiHealthy: boolean | null;
}

const navItems = [
  { label: "Projects", href: "/dashboard", icon: FolderKanban, active: true },
  { label: "Media Assets", href: "/dashboard", icon: HardDrive, active: false },
  { label: "Settings", href: "/dashboard", icon: Settings, active: false },
];

export function Sidebar({ onCreateProject, apiHealthy }: SidebarProps) {
  return (
    <aside className="flex h-screen w-64 shrink-0 flex-col border-r border-zinc-800 bg-[#111114]">
      <div className="flex h-14 items-center justify-between border-b border-zinc-800 px-4">
        <Link href="/" className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-md border border-zinc-700 bg-zinc-900 text-blue-500">
            <Clapperboard className="h-4 w-4" />
          </div>
          <span className="text-sm font-semibold tracking-tight text-zinc-100">
            ClipGemini
          </span>
        </Link>
        <Link
          href="/"
          title="Back to Landing"
          className="rounded-md p-1.5 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
        >
          <Home className="h-4 w-4" />
        </Link>
      </div>

      <div className="p-4">
        <Button onClick={onCreateProject} className="w-full justify-start">
          <Plus className="h-4 w-4" />
          Create Project
        </Button>
      </div>

      <nav className="flex-1 space-y-1 px-3">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <Link
              key={item.label}
              href={item.href}
              className={cn(
                "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors",
                item.active
                  ? "bg-zinc-800/90 font-medium text-zinc-100"
                  : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
              )}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-zinc-800 p-4">
        <div className="flex items-center justify-between text-xs">
          <span className="text-zinc-500">Backend API</span>
          {apiHealthy === true && <Badge variant="success">Connected</Badge>}
          {apiHealthy === false && <Badge variant="muted">Offline</Badge>}
          {apiHealthy === null && <Badge variant="muted">Checking</Badge>}
        </div>
      </div>
    </aside>
  );
}
