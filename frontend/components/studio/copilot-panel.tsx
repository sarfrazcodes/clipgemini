"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, Bot, Loader2, Send, Sparkles, Wand2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError, apiClient } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type { CopilotMessageRead } from "@/types/copilot";
import type { CreativeMode } from "@/types/creative-brief";
import type {
  CopilotSuggestionItem,
  StructuredErrorDetails,
  StudioAssetRequestRead,
} from "@/types/cloud-ai";

const VIRAL_COMMANDS = [
  "Add captions in Bold style",
  "Change aspect ratio to 9:16",
  "Make the first clip shorter",
  "Switch caption style to Karaoke",
  "Change aspect ratio to 16:9",
];

const BRAND_COMMANDS = [
  "Lead with our product demo",
  "Add Bold feature callouts",
  "Change aspect ratio to 16:9",
  "Keep captions clear and minimal",
];

interface CopilotPanelProps {
  projectId: string;
  creativeMode?: CreativeMode;
  defaultVideoAssetId?: string | null;
  messages: CopilotMessageRead[];
  onMessagesChange: React.Dispatch<React.SetStateAction<CopilotMessageRead[]>>;
}

export function CopilotPanel({
  projectId,
  creativeMode = "viral_reel",
  defaultVideoAssetId = null,
  messages,
  onMessagesChange,
}: CopilotPanelProps) {
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [autoCreating, setAutoCreating] = useState(false);
  const [lastPrompt, setLastPrompt] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [errorDetails, setErrorDetails] = useState<StructuredErrorDetails | undefined>(undefined);
  const [suggestions, setSuggestions] = useState<CopilotSuggestionItem[]>([]);
  const [assetRequests, setAssetRequests] = useState<StudioAssetRequestRead[]>([]);
  const sendingRef = useRef(false);
  const reqSeqRef = useRef(0);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const { dirty, commitSave, applyRemotePlan, planDoc } = useStudioStore();

  useEffect(() => {
    let active = true;
    Promise.all([
      apiClient.getCopilotSuggestions(projectId).catch(() => null),
      apiClient.listAssetRequests(projectId, "pending").catch(() => []),
    ]).then(([sugRes, reqs]) => {
      if (!active) return;
      if (sugRes?.suggestions?.length) {
        setSuggestions(
          sugRes.suggestions.map((s) =>
            typeof s === "string"
              ? { label: s, prompt: s, category: "smart" }
              : s
          )
        );
      }
      setAssetRequests(reqs);
    });
    return () => {
      active = false;
    };
  }, [projectId, messages.length, creativeMode]);

  async function handleSkipRequest(requestId: string) {
    try {
      await apiClient.skipAssetRequest(requestId);
      setAssetRequests((prev) => prev.filter((r) => r.id !== requestId));
    } catch {
      // ignore non-critical skip error
    }
  }

  async function handleAutoCreateReel() {
    if (sendingRef.current || autoCreating) return;
    const targetAssetId =
      defaultVideoAssetId || planDoc.clips[0]?.asset_id || "";
    if (!targetAssetId) {
      setError("Upload a video clip on the left panel first to run Auto Create Reel.");
      return;
    }
    setAutoCreating(true);
    setError(null);
    try {
      await apiClient.autoCreateReel(projectId, {
        asset_id: targetAssetId,
        aspect_ratio:
          planDoc.aspect_ratio === "16:9" || planDoc.aspect_ratio === "1:1"
            ? planDoc.aspect_ratio
            : "9:16",
        caption_style: "bold",
      });
      const [plan, reqs] = await Promise.all([
        apiClient.getLatestEditingPlan(projectId),
        apiClient.listAssetRequests(projectId, "pending").catch(() => []),
      ]);
      if (plan) {
        applyRemotePlan(plan);
      }
      setAssetRequests(reqs);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Auto Create Reel failed."
      );
    } finally {
      setAutoCreating(false);
    }
  }

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, sending, error]);

  async function handleSend(textOverride?: string) {
    if (sendingRef.current) return;
    const text = (textOverride ?? input).trim();
    if (!text) return;

    sendingRef.current = true;
    setSending(true);
    setLastPrompt(text);
    setError(null);
    setErrorDetails(undefined);
    if (!textOverride) setInput("");

    reqSeqRef.current += 1;
    const clientRequestId =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `req-${reqSeqRef.current}`;

    try {
      if (dirty) {
        await commitSave("Pre-copilot autosave");
      }

      const optimisticUser: CopilotMessageRead = {
        id: `tmp-${clientRequestId}`,
        project_id: projectId,
        role: "user",
        content: text,
        operations: [],
        resulting_plan_version: null,
        status: "completed",
        error_message: null,
        created_at: "",
      };
      onMessagesChange((prev) => [...prev, optimisticUser]);

      const res = await apiClient.sendCopilotMessage(
        projectId,
        text,
        clientRequestId
      );
      if (res.plan) {
        applyRemotePlan(res.plan);
      }
      onMessagesChange((prev) => {
        if (prev.some((m) => m.id === res.assistant_message.id)) return prev;
        return [...prev, res.assistant_message];
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
        setErrorDetails(err.details);
      } else {
        setError(
          err instanceof Error ? err.message : "AI Copilot request failed."
        );
      }
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }

  return (
    <aside className="flex h-full min-w-0 flex-col overflow-hidden bg-[#111114]">
      <div className="flex h-11 shrink-0 items-center justify-between border-b border-zinc-800/80 px-3.5">
        <div className="flex items-center gap-2">
          <div className="flex h-6 w-6 items-center justify-center rounded-full bg-blue-500/15">
            <Sparkles className="h-3.5 w-3.5 text-blue-400" />
          </div>
          <span className="text-xs font-semibold text-zinc-100">
            ClipGemini Copilot
          </span>
        </div>
        <span className="rounded-full border border-zinc-800 bg-zinc-900 px-2.5 py-0.5 text-[10px] text-zinc-400">
          {creativeMode === "brand_promo" ? "Brand Promo" : "Viral Reel"}
        </span>
      </div>

      {/* Chat History */}
      <div className="flex-1 space-y-3 overflow-y-auto p-3.5 min-h-0">
        {messages.length === 0 ? (
          <div className="space-y-2 rounded-2xl border border-zinc-800/80 bg-[#09090b] p-3.5 text-xs text-zinc-400 shadow-sm">
            <div className="flex items-center gap-2 text-zinc-200">
              <Bot className="h-4 w-4 text-blue-400" />
              <span className="font-medium">Ready to co-edit</span>
            </div>
            <p className="leading-relaxed">
              Ask me to trim clips, add or restyle captions, change aspect
              ratio, or adjust pacing. Manual edits are preserved.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-2xl border px-3.5 py-2.5 text-xs shadow-sm ${msg.role === "user"
                ? "ml-6 rounded-br-sm border-blue-800/50 bg-blue-600/20 text-zinc-100"
                : "mr-3 rounded-bl-sm border-zinc-800/90 bg-[#09090b] text-zinc-200"
                }`}
            >
              <p className="leading-relaxed whitespace-pre-wrap break-words">{msg.content}</p>
              {msg.operations?.length > 0 && (
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <span className="rounded-full bg-zinc-800/90 px-2 py-0.5 font-mono text-[10px] text-blue-400">
                    {msg.operations.length} op(s)
                    {msg.resulting_plan_version
                      ? ` · v${msg.resulting_plan_version}`
                      : ""}
                  </span>
                </div>
              )}
            </div>
          ))
        )}

        {sending && (
          <div className="mr-4 flex items-center gap-2 rounded-2xl border border-zinc-800/80 bg-[#09090b] px-3.5 py-2.5 text-xs text-zinc-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-400" />
            <span>Applying edits to timeline...</span>
          </div>
        )}

        {error && (
          <div className="space-y-1.5 rounded-2xl border border-red-900/60 bg-red-950/40 px-3.5 py-2.5 text-[11px] text-red-300">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-start gap-2 min-w-0">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-400" />
                <span className="break-words">{error}</span>
              </div>
              {lastPrompt && (
                <button
                  type="button"
                  disabled={sending}
                  onClick={() => void handleSend(lastPrompt)}
                  className="shrink-0 rounded bg-red-900/60 px-2 py-0.5 text-[9px] font-semibold text-red-100 hover:bg-red-800"
                >
                  Retry
                </button>
              )}
            </div>
            {errorDetails?.validation_errors &&
              errorDetails.validation_errors.length > 0 && (
                <ul className="max-h-24 space-y-1 overflow-y-auto rounded bg-black/40 p-1.5 font-mono text-[9px] text-red-200">
                  {errorDetails.validation_errors.map((ve, i) => (
                    <li key={`${ve.field_location}-${i}`} className="break-words">
                      {ve.field_location}: {ve.message}
                    </li>
                  ))}
                </ul>
              )}
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Pending Structured Asset Requests */}
      {assetRequests.length > 0 && (
        <div className="shrink-0 space-y-1.5 border-t border-zinc-800/80 bg-amber-950/20 px-3 py-2">
          {assetRequests.slice(0, 2).map((req) => (
            <div
              key={req.id}
              className="flex items-start justify-between gap-2 rounded-xl border border-amber-800/40 bg-zinc-950/80 px-2.5 py-2 text-[11px]"
            >
              <div className="min-w-0">
                <div className="font-medium text-amber-300">
                  Needed ({req.requested_media_type}): {req.title}
                </div>
                <p className="mt-0.5 line-clamp-2 text-[10px] text-zinc-400">
                  {req.reason}
                </p>
              </div>
              <button
                type="button"
                onClick={() => void handleSkipRequest(req.id)}
                title="Skip request"
                className="shrink-0 rounded-md p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-300"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Suggested Commands & Auto Create Reel */}
      <div className="shrink-0 border-t border-zinc-800/80 px-3 py-2.5">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
            Smart Suggestions
          </span>
          <button
            type="button"
            disabled={sending || autoCreating}
            onClick={() => void handleAutoCreateReel()}
            className="inline-flex items-center gap-1 rounded-full border border-purple-500/40 bg-purple-500/10 px-2.5 py-0.5 text-[10px] font-medium text-purple-300 transition-colors hover:bg-purple-500/20 disabled:opacity-50"
          >
            {autoCreating ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Wand2 className="h-3 w-3" />
            )}
            Auto Create Reel
          </button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {(suggestions.length > 0
            ? suggestions.map((s) => ({ label: s.label, prompt: s.prompt }))
            : (creativeMode === "brand_promo" ? BRAND_COMMANDS : VIRAL_COMMANDS).map(
              (cmd) => ({ label: cmd, prompt: cmd })
            )
          ).map((cmd) => (
            <button
              key={cmd.label}
              type="button"
              disabled={sending || autoCreating}
              onClick={() => void handleSend(cmd.prompt)}
              className="rounded-full border border-zinc-800 bg-[#09090b] px-2.5 py-1 text-[10px] text-zinc-400 transition-colors hover:border-zinc-700 hover:bg-zinc-900 hover:text-zinc-200 disabled:opacity-50"
            >
              {cmd.label}
            </button>
          ))}
        </div>
      </div>

      {/* Prompt Input Fixed at Bottom */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void handleSend();
        }}
        className="shrink-0 border-t border-zinc-800/80 p-3"
      >
        <div className="flex items-center gap-2 rounded-2xl border border-zinc-800 bg-[#09090b] px-3 py-1.5 focus-within:border-blue-500">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Instruct ClipGemini Copilot..."
            disabled={sending}
            className="min-w-0 flex-1 bg-transparent text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none"
          />
          <Button
            type="submit"
            size="sm"
            disabled={sending || !input.trim()}
            className="h-7 w-7 shrink-0 rounded-full p-0"
          >
            {sending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
          </Button>
        </div>
      </form>
    </aside>
  );
}
