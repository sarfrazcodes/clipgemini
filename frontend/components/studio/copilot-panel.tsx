"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, Bot, Loader2, Send, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import { useStudioStore } from "@/stores/studio-store";
import type { CopilotMessageRead } from "@/types/copilot";

const SUGGESTED_COMMANDS = [
  "Add captions in Bold style",
  "Change aspect ratio to 9:16",
  "Make the first clip shorter",
  "Switch caption style to Karaoke",
  "Change aspect ratio to 16:9",
];

interface CopilotPanelProps {
  projectId: string;
  messages: CopilotMessageRead[];
  onMessagesChange: React.Dispatch<React.SetStateAction<CopilotMessageRead[]>>;
}

export function CopilotPanel({
  projectId,
  messages,
  onMessagesChange,
}: CopilotPanelProps) {
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sendingRef = useRef(false);
  const reqSeqRef = useRef(0);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const { dirty, commitSave, applyRemotePlan } = useStudioStore();

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, sending, error]);

  async function handleSend(textOverride?: string) {
    if (sendingRef.current) return;
    const text = (textOverride ?? input).trim();
    if (!text) return;

    sendingRef.current = true;
    setSending(true);
    setError(null);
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
      setError(
        err instanceof Error ? err.message : "AI Copilot request failed."
      );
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
          Shared Timeline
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
              className={`rounded-2xl border px-3.5 py-2.5 text-xs shadow-sm ${
                msg.role === "user"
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
          <div className="flex items-start gap-2 rounded-2xl border border-red-900/60 bg-red-950/40 px-3.5 py-2.5 text-[11px] text-red-300">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-400" />
            <span className="break-words">{error}</span>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Suggested Commands */}
      <div className="shrink-0 border-t border-zinc-800/80 px-3 py-2.5">
        <div className="flex flex-wrap gap-1.5">
          {SUGGESTED_COMMANDS.map((cmd) => (
            <button
              key={cmd}
              type="button"
              disabled={sending}
              onClick={() => void handleSend(cmd)}
              className="rounded-full border border-zinc-800 bg-[#09090b] px-2.5 py-1 text-[10px] text-zinc-400 transition-colors hover:border-zinc-700 hover:bg-zinc-900 hover:text-zinc-200 disabled:opacity-50"
            >
              {cmd}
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
