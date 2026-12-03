import Link from "next/link";
import { ArrowRight, Clapperboard, Film, Layers, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function LandingPage() {
  return (
    <div className="flex min-h-screen flex-col bg-[#09090b] text-zinc-100">
      <header className="border-b border-zinc-800/80 bg-[#09090b]/95">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-md border border-zinc-700 bg-zinc-900 text-blue-500">
              <Clapperboard className="h-4 w-4" />
            </div>
            <span className="text-sm font-semibold tracking-tight text-zinc-100">
              ClipGemini
            </span>
          </Link>

          <nav className="flex items-center gap-4">
            <Link
              href="/dashboard"
              className="text-sm text-zinc-400 transition-colors hover:text-zinc-100"
            >
              Dashboard
            </Link>
            <Link href="/dashboard">
              <Button size="sm">
                Open Studio
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center px-6 py-20">
        <div className="grid items-center gap-12 lg:grid-cols-[1.2fr_0.8fr]">
          <div className="max-w-3xl space-y-6">
            <div className="inline-flex items-center gap-2 rounded-full border border-zinc-800 bg-zinc-900/80 px-3 py-1 text-xs font-medium text-zinc-300">
              <Sparkles className="h-3.5 w-3.5 text-blue-500" />
              Conversational Video Editing Studio
            </div>

            <h1 className="text-4xl font-semibold tracking-tight text-zinc-50 sm:text-5xl">
              Direct your cut in plain language. Render with precision.
            </h1>

            <p className="max-w-2xl text-base leading-relaxed text-zinc-400 sm:text-lg">
              Upload raw camera clips, describe the story, pacing, and tone you
              want, and let ClipGemini assemble a structured editing plan you can
              inspect and refine conversationally.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link href="/dashboard">
                <Button size="lg">
                  Launch Workspace
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
              <Link href="/dashboard">
                <Button variant="outline" size="lg">
                  View Projects
                </Button>
              </Link>
            </div>
          </div>

          <div className="flex justify-center lg:justify-end">
            <div className="w-full max-w-sm rounded-3xl border border-zinc-800/80 bg-white p-6 shadow-2xl shadow-blue-950/30">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src="/branding/clipgemini-logo.png"
                alt="ClipGemini — AI-powered reel editing"
                className="h-auto w-full object-contain"
              />
            </div>
          </div>
        </div>

        <section className="mt-20 grid gap-4 border-t border-zinc-800/80 pt-12 md:grid-cols-3">
          <div className="rounded-lg border border-zinc-800 bg-[#111114] p-6">
            <Film className="h-5 w-5 text-blue-500" />
            <h2 className="mt-4 text-sm font-semibold text-zinc-100">
              Multi-Clip Understanding
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-zinc-400">
              Analyze raw footage, speech transcripts, and pacing before
              committing to a cut.
            </p>
          </div>

          <div className="rounded-lg border border-zinc-800 bg-[#111114] p-6">
            <Layers className="h-5 w-5 text-blue-500" />
            <h2 className="mt-4 text-sm font-semibold text-zinc-100">
              Versioned Edit Plans
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-zinc-400">
              Every instruction produces a deterministic, schema-validated
              timeline you can iterate on.
            </p>
          </div>

          <div className="rounded-lg border border-zinc-800 bg-[#111114] p-6">
            <Clapperboard className="h-5 w-5 text-blue-500" />
            <h2 className="mt-4 text-sm font-semibold text-zinc-100">
              Controlled FFmpeg Rendering
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-zinc-400">
              AI decisions stay cleanly separated from media execution for
              reliable, cloud-ready exports.
            </p>
          </div>
        </section>
      </main>

      <footer className="border-t border-zinc-800/80 py-6">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 text-xs text-zinc-500">
          <span>ClipGemini</span>
          <span>Studio Foundation v0.1</span>
        </div>
      </footer>
    </div>
  );
}
