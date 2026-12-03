"use client";

import { useMemo, useState } from "react";
import { AlertCircle, Loader2, Megaphone, Sparkles, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type { BrandPromoResponse } from "@/types/brand-promo";
import type { PromoTypographyPreset } from "@/types/editing-plan";
import type { MediaAsset } from "@/types/media";

interface BrandPromoModalProps {
  projectId: string;
  assets: MediaAsset[];
  onCompleted: (res: BrandPromoResponse) => void;
  onClose: () => void;
}

const PROMO_STYLES = [
  { id: "product_launch", label: "Product Launch" },
  { id: "website_walkthrough", label: "Website Walkthrough" },
  { id: "feature_showcase", label: "Feature Showcase" },
  { id: "problem_solution", label: "Problem -> Solution" },
  { id: "brand_awareness", label: "Brand Awareness" },
  { id: "portfolio", label: "Portfolio Promo" },
  { id: "app_demo", label: "Application Demo" },
];

const TYPOGRAPHY_PRESETS: { id: PromoTypographyPreset; label: string }[] = [
  { id: "premium_tech", label: "Premium Technology" },
  { id: "minimal_modern", label: "Minimal Modern" },
  { id: "cinematic", label: "Cinematic" },
  { id: "energetic_startup", label: "Energetic Startup" },
  { id: "clean_corporate", label: "Clean Corporate" },
];

export function BrandPromoModal({
  projectId,
  assets,
  onCompleted,
  onClose,
}: BrandPromoModalProps) {
  const audioAssets = useMemo(
    () => assets.filter((a) => a.content_type.startsWith("audio/")),
    [assets]
  );
  const logoAssets = useMemo(
    () => assets.filter((a) => a.asset_role === "brand_logo"),
    [assets]
  );

  const [prompt, setPrompt] = useState(
    "Create a polished product promotional video introducing our product, highlighting real features from our screenshots, and ending with a clear call to action."
  );
  const [aspectRatio, setAspectRatio] = useState<"9:16" | "16:9" | "1:1">("16:9");
  const [duration, setDuration] = useState("30");
  const [editingStyle, setEditingStyle] = useState("product_launch");
  const [typographyPreset, setTypographyPreset] =
    useState<PromoTypographyPreset>("premium_tech");
  const [animationIntensity, setAnimationIntensity] = useState(0.45);
  const [transitionIntensity, setTransitionIntensity] = useState<
    "minimal" | "balanced" | "dynamic"
  >("balanced");
  const [voiceoverId, setVoiceoverId] = useState(
    () =>
      audioAssets.find((a) =>
        ["narration", "dialogue"].includes(a.asset_role || "")
      )?.id ?? ""
  );
  const [soundtrackId, setSoundtrackId] = useState(
    () => audioAssets.find((a) => a.asset_role === "soundtrack")?.id ?? ""
  );
  const [logoId, setLogoId] = useState(() => logoAssets[0]?.id ?? "");
  const [duckUnderVo, setDuckUnderVo] = useState(true);
  const [githubUrl, setGithubUrl] = useState("");
  const [analyzingRepo, setAnalyzingRepo] = useState(false);
  const [repoBriefSummary, setRepoBriefSummary] = useState<string | null>(null);
  const [generatingTts, setGeneratingTts] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleAnalyzeGithub() {
    if (!githubUrl.trim()) return;
    setAnalyzingRepo(true);
    setError(null);
    try {
      const res = await apiClient.analyzeGithubRepo(projectId, githubUrl.trim());
      const brief = res.analysis_json as Record<string, unknown>;
      const productName = String(brief.product_name || res.repo_name);
      const tagline = String(brief.tagline || "");
      setRepoBriefSummary(
        tagline ? `${productName}: ${tagline}` : `Analyzed ${productName}`
      );
      if (typeof brief.suggested_narration_script === "string" && brief.suggested_narration_script) {
        setPrompt(brief.suggested_narration_script);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to analyze GitHub repository."
      );
    } finally {
      setAnalyzingRepo(false);
    }
  }

  async function handleGenerateTts() {
    if (!prompt.trim()) return;
    setGeneratingTts(true);
    setError(null);
    try {
      const res = await apiClient.generateTts(projectId, {
        text: prompt.trim().slice(0, 1200),
      });
      setVoiceoverId(res.asset.id);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to generate TTS voiceover."
      );
    } finally {
      setGeneratingTts(false);
    }
  }

  async function handleSubmit(autoRender: boolean) {
    setRunning(true);
    setError(null);
    try {
      const res = await apiClient.runBrandPromo(projectId, {
        prompt: prompt.trim(),
        aspect_ratio: aspectRatio,
        target_duration_seconds: Math.max(5, Math.min(300, Number(duration) || 30)),
        editing_style: editingStyle,
        typography_preset: typographyPreset,
        animation_intensity: animationIntensity,
        transition_intensity: transitionIntensity,
        voiceover_asset_id: voiceoverId || null,
        soundtrack_asset_id: soundtrackId || null,
        logo_asset_id: logoId || null,
        voiceover_volume: 1.0,
        background_music_volume: 0.3,
        duck_music_under_voiceover: duckUnderVo,
        mute_original_audio: false,
        auto_render: autoRender,
      });
      onCompleted(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Brand Promo generation failed."
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-[#0d0d10] shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-purple-500/15 text-purple-400">
              <Megaphone className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">
                Brand Promo Director
              </h2>
              <p className="text-[11px] text-zinc-400">
                Curates product shots & screenshots, applies animated motion graphics, logo overlay, typography, and voiceover mix
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1">
              <span className="text-zinc-400">Promo Format</span>
              <select
                value={editingStyle}
                onChange={(e) => setEditingStyle(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                {PROMO_STYLES.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Typography Style</span>
              <select
                value={typographyPreset}
                onChange={(e) =>
                  setTypographyPreset(e.target.value as PromoTypographyPreset)
                }
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                {TYPOGRAPHY_PRESETS.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Target Duration (sec)</span>
              <input
                type="number"
                min={5}
                max={300}
                value={duration}
                onChange={(e) => setDuration(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              />
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1">
              <span className="text-zinc-400">Aspect Ratio</span>
              <select
                value={aspectRatio}
                onChange={(e) =>
                  setAspectRatio(e.target.value as "9:16" | "16:9" | "1:1")
                }
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="16:9">16:9 Landscape</option>
                <option value="9:16">9:16 Vertical</option>
                <option value="1:1">1:1 Square</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Transition Intensity</span>
              <select
                value={transitionIntensity}
                onChange={(e) =>
                  setTransitionIntensity(
                    e.target.value as "minimal" | "balanced" | "dynamic"
                  )
                }
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="minimal">Minimal</option>
                <option value="balanced">Balanced</option>
                <option value="dynamic">Dynamic</option>
              </select>
            </label>

            <label className="space-y-1">
              <div className="flex justify-between text-zinc-400">
                <span>Motion Intensity</span>
                <span className="font-mono">{Math.round(animationIntensity * 100)}%</span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={animationIntensity}
                onChange={(e) => setAnimationIntensity(Number(e.target.value))}
                className="w-full accent-purple-500"
              />
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1">
              <span className="text-zinc-400">Brand Logo Overlay</span>
              <select
                value={logoId}
                onChange={(e) => setLogoId(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="">Auto-detect / None</option>
                {assets
                  .filter((a) => a.content_type.startsWith("image/"))
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.original_filename}
                    </option>
                  ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Voiceover Track</span>
              <select
                value={voiceoverId}
                onChange={(e) => setVoiceoverId(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="">No voiceover</option>
                {audioAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.original_filename}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-zinc-400">Background Music</span>
              <select
                value={soundtrackId}
                onChange={(e) => setSoundtrackId(e.target.value)}
                className="h-8 w-full rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 text-zinc-200"
              >
                <option value="">No music</option>
                {audioAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.original_filename}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <label className="flex items-center gap-2 text-zinc-300">
            <input
              type="checkbox"
              checked={duckUnderVo}
              onChange={(e) => setDuckUnderVo(e.target.checked)}
            />
            Duck background music under voiceover
          </label>

          <div className="space-y-2 rounded-xl border border-zinc-800/80 bg-zinc-950/60 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-zinc-400">Public GitHub Repo (Optional)</span>
              {repoBriefSummary && (
                <span className="truncate text-[11px] text-emerald-400">
                  {repoBriefSummary}
                </span>
              )}
            </div>
            <div className="flex gap-2">
              <input
                type="url"
                value={githubUrl}
                onChange={(e) => setGithubUrl(e.target.value)}
                placeholder="https://github.com/owner/repo"
                className="min-w-0 flex-1 rounded-lg border border-zinc-800 bg-[#09090b] px-2.5 py-1.5 text-zinc-100 placeholder:text-zinc-600"
              />
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={analyzingRepo || !githubUrl.trim()}
                onClick={() => void handleAnalyzeGithub()}
              >
                {analyzingRepo ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "Analyze"}
              </Button>
            </div>
          </div>

          <label className="block space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-zinc-400">Promotional Instructions / Narration</span>
              <button
                type="button"
                disabled={generatingTts || !prompt.trim()}
                onClick={() => void handleGenerateTts()}
                className="text-[11px] text-purple-400 hover:text-purple-300 disabled:opacity-50"
              >
                {generatingTts ? "Generating Voiceover..." : "Generate AI Voiceover (TTS)"}
              </button>
            </div>
            <textarea
              rows={3}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="w-full resize-none rounded-xl border border-zinc-800 bg-[#09090b] p-3 text-zinc-100"
            />
          </label>

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-red-900/60 bg-red-950/40 px-3 py-2 text-red-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2.5 border-t border-zinc-800 px-5 py-3.5">
          <Button type="button" variant="ghost" onClick={onClose} disabled={running}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={running}
            onClick={() => void handleSubmit(false)}
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            Generate Storyboard to Timeline
          </Button>
          <Button
            type="button"
            disabled={running}
            onClick={() => void handleSubmit(true)}
            className="bg-purple-600 text-white hover:bg-purple-500"
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Megaphone className="h-3.5 w-3.5" />}
            Generate & Render Promo MP4
          </Button>
        </div>
      </div>
    </div>
  );
}
