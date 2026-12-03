"use client";

import { useState } from "react";
import {
  AlertTriangle,
  Clapperboard,
  Loader2,
  Megaphone,
  Save,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import type {
  CreativeMode,
  ProjectCreativeBriefRead,
} from "@/types/creative-brief";

interface CreativeBriefModalProps {
  projectId: string;
  brief: ProjectCreativeBriefRead;
  hasUnsavedTimelineEdits: boolean;
  onUpdated: (updated: ProjectCreativeBriefRead) => void;
  onClose: () => void;
}

export function CreativeBriefModal({
  projectId,
  brief,
  hasUnsavedTimelineEdits,
  onUpdated,
  onClose,
}: CreativeBriefModalProps) {
  const [mode, setMode] = useState<CreativeMode>(brief.creative_mode);
  const [purpose, setPurpose] = useState(brief.project_purpose ?? "");
  const [brandName, setBrandName] = useState(brief.brand_name ?? "");
  const [productName, setProductName] = useState(brief.product_name ?? "");
  const [productDesc, setProductDesc] = useState(brief.product_description ?? "");
  const [audience, setAudience] = useState(brief.target_audience ?? "");
  const [benefitsText, setBenefitsText] = useState(
    (brief.product_benefits ?? []).join(", ")
  );
  const [keyMessagesText, setKeyMessagesText] = useState(
    (brief.key_messages ?? []).join(", ")
  );
  const [cta, setCta] = useState(brief.call_to_action ?? "");
  const [platform, setPlatform] = useState(brief.platform ?? "Instagram Reels");
  const [duration, setDuration] = useState(String(brief.desired_duration ?? 30));
  const [editingStyle, setEditingStyle] = useState(
    brief.editing_style ?? (brief.creative_mode === "brand_promo" ? "promotional" : "viral")
  );
  const [tone, setTone] = useState(brief.tone ?? "energetic");
  const [instructions, setInstructions] = useState(
    brief.additional_instructions ?? ""
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const modeChanged = mode !== brief.creative_mode;

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const updated = await apiClient.updateCreativeBrief(projectId, {
        creative_mode: mode,
        project_purpose: purpose.trim() || null,
        brand_name: mode === "brand_promo" ? brandName.trim() || null : null,
        product_name: mode === "brand_promo" ? productName.trim() || null : null,
        product_description:
          mode === "brand_promo" ? productDesc.trim() || null : null,
        target_audience: audience.trim() || null,
        product_benefits:
          mode === "brand_promo"
            ? benefitsText
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
            : [],
        key_messages: keyMessagesText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        call_to_action: mode === "brand_promo" ? cta.trim() || null : null,
        platform: platform.trim() || null,
        desired_duration: Number(duration) || 30,
        editing_style: editingStyle.trim() || null,
        tone: tone.trim() || null,
        additional_instructions: instructions.trim() || null,
      });
      onUpdated(updated);
      onClose();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to save creative brief."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-[#0d0d10] shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">
              Creative Mode & Persistent Brief
            </h2>
            <p className="text-[11px] text-zinc-400">
              Saved to database and reconstructed before every Gemini Copilot & Director request
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSave} className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          {/* Mode Switcher */}
          <div className="grid grid-cols-2 gap-2.5">
            <button
              type="button"
              onClick={() => setMode("brand_promo")}
              className={`flex items-center gap-2.5 rounded-xl border p-3 text-left transition ${
                mode === "brand_promo"
                  ? "border-purple-500 bg-purple-500/15 text-zinc-100"
                  : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
              }`}
            >
              <Megaphone className="h-4 w-4 text-purple-400" />
              <div>
                <div className="font-semibold">Brand Promo</div>
                <div className="text-[10px] text-zinc-400">
                  Product, brand & CTA focused
                </div>
              </div>
            </button>
            <button
              type="button"
              onClick={() => setMode("viral_reel")}
              className={`flex items-center gap-2.5 rounded-xl border p-3 text-left transition ${
                mode === "viral_reel"
                  ? "border-blue-500 bg-blue-500/15 text-zinc-100"
                  : "border-zinc-800 bg-[#09090b] text-zinc-400 hover:border-zinc-700"
              }`}
            >
              <Clapperboard className="h-4 w-4 text-blue-400" />
              <div>
                <div className="font-semibold">Viral Reel</div>
                <div className="text-[10px] text-zinc-400">
                  Hook, beat-sync & storytelling
                </div>
              </div>
            </button>
          </div>

          {modeChanged && hasUnsavedTimelineEdits && (
            <div className="flex items-center gap-2 rounded-xl border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-[11px] text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
              <span>
                You have unsaved timeline edits. Switching modes preserves your timeline, but consider saving first.
              </span>
            </div>
          )}

          {mode === "brand_promo" ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="text-zinc-400">Brand Name</span>
                <input
                  value={brandName}
                  onChange={(e) => setBrandName(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="e.g. ClipGemini"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-400">Product Name</span>
                <input
                  value={productName}
                  onChange={(e) => setProductName(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="e.g. AI Studio"
                />
              </label>
              <label className="space-y-1 sm:col-span-2">
                <span className="text-zinc-400">Product Description</span>
                <textarea
                  rows={2}
                  value={productDesc}
                  onChange={(e) => setProductDesc(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="What does the product do and why does it matter?"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-400">Target Audience</span>
                <input
                  value={audience}
                  onChange={(e) => setAudience(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="e.g. Startup founders & creators"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-400">Call to Action</span>
                <input
                  value={cta}
                  onChange={(e) => setCta(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="e.g. Try free today"
                />
              </label>
              <label className="space-y-1 sm:col-span-2">
                <span className="text-zinc-400">Product Benefits (comma-separated)</span>
                <input
                  value={benefitsText}
                  onChange={(e) => setBenefitsText(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="Fast setup, Beat-synced cuts, Auto captions"
                />
              </label>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1 sm:col-span-2">
                <span className="text-zinc-400">Reel Purpose / Story</span>
                <input
                  value={purpose}
                  onChange={(e) => setPurpose(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                  placeholder="e.g. High-energy travel montage synced to beat drops"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-400">Editing Style</span>
                <input
                  value={editingStyle}
                  onChange={(e) => setEditingStyle(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-400">Tone</span>
                <input
                  value={tone}
                  onChange={(e) => setTone(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
                />
              </label>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="text-zinc-400">Platform</span>
              <input
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
              />
            </label>
            <label className="space-y-1">
              <span className="text-zinc-400">Target Duration (sec)</span>
              <input
                type="number"
                min={3}
                max={600}
                value={duration}
                onChange={(e) => setDuration(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
              />
            </label>
            <label className="space-y-1 sm:col-span-2">
              <span className="text-zinc-400">Key Messages (comma-separated)</span>
              <input
                value={keyMessagesText}
                onChange={(e) => setKeyMessagesText(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
              />
            </label>
            <label className="space-y-1 sm:col-span-2">
              <span className="text-zinc-400">Additional Creative Instructions</span>
              <textarea
                rows={2}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2 text-zinc-100"
              />
            </label>
          </div>

          {error && <p className="text-xs text-red-400">{error}</p>}

          <div className="flex justify-end gap-2 border-t border-zinc-800 pt-3">
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
              Save Creative Brief
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
