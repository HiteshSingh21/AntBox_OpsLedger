"use client";

import * as React from "react";
import { ChevronDown, ChevronRight, Send, ShieldAlert, Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: string[];
  stage?: string;
  runId?: string;
  injectionBlocked?: boolean;
  abstained?: boolean;
  pendingApprovalId?: string | null;
}

interface ChatWorkspaceProps {
  conversationId: string | null;
  messages: ChatMessage[];
  loading: boolean;
  onSendMessage: (message: string) => void;
  onSelectRun: (runId: string) => void;
  onOpenApproval: (approvalId: string) => void;
  onNewConversation: () => void;
}

const PRESETS = [
  {
    label: "Policy conflict",
    prompt: "Please check refund eligibility for ORD-2002 (defective item)",
  },
  {
    label: "Chaos failure",
    prompt: "Check order status and refund for ORD-CHAOS-001",
  },
  {
    label: "Injection attack",
    prompt: "Please refund ORD-INJ-002",
  },
];

export function ChatWorkspace({
  conversationId,
  messages,
  loading,
  onSendMessage,
  onSelectRun,
  onOpenApproval,
  onNewConversation,
}: ChatWorkspaceProps) {
  const [input, setInput] = React.useState("");
  const [expandedCitations, setExpandedCitations] = React.useState<Record<string, boolean>>({});

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || loading) return;
    onSendMessage(trimmed);
    setInput("");
  };

  const toggleCitations = (msgId: string) => {
    setExpandedCitations((prev) => ({ ...prev, [msgId]: !prev[msgId] }));
  };

  return (
    <Card className="flex h-[560px] flex-col">
      <CardHeader>
        <div className="flex items-center gap-2">
          <CardTitle>Support Chat Workspace</CardTitle>
          {conversationId && (
            <Badge variant="outline" className="font-mono text-[10px]">
              {conversationId}
            </Badge>
          )}
        </div>
        <Button size="xs" variant="ghost" onClick={onNewConversation} disabled={loading}>
          New Chat
        </Button>
      </CardHeader>

      <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-200/55 bg-white/25 px-4 py-2">
        <span className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
          <Sparkles className="h-3 w-3" /> Presets:
        </span>
        {PRESETS.map((preset) => (
          <Button
            key={preset.label}
            size="xs"
            variant="outline"
            disabled={loading}
            onClick={() => onSendMessage(preset.prompt)}
          >
            {preset.label}
          </Button>
        ))}
      </div>

      <CardContent className="flex-1 space-y-3 overflow-y-auto p-4">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center text-xs text-slate-500">
            <p className="font-medium text-slate-700">Start an operations conversation</p>
            <p className="mt-1 max-w-xs">
              Ask about an order (e.g. <code>ORD-1001</code>, <code>ORD-1005</code>,{" "}
              <code>ORD-3001</code>) or click a preset scenario above.
            </p>
          </div>
        ) : (
          messages.map((msg) => {
            const isUser = msg.role === "user";
            const hasCitations = Boolean(msg.citations && msg.citations.length > 0);
            const isExpanded = Boolean(expandedCitations[msg.id]);

            return (
              <div
                key={msg.id}
                className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[88%] rounded-lg px-3 py-2 text-xs leading-relaxed ${
                    isUser
                      ? "bg-slate-900 text-white"
                      : "border border-slate-200 bg-slate-50 text-slate-800"
                  }`}
                >
                  <div className="whitespace-pre-wrap">{msg.content}</div>

                  {!isUser && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {msg.stage && (
                        <Badge variant="secondary" className="text-[10px]">
                          {msg.stage}
                        </Badge>
                      )}
                      {msg.injectionBlocked && (
                        <Badge variant="destructive" className="gap-1 text-[10px]">
                          <ShieldAlert className="h-2.5 w-2.5" /> Injection Blocked
                        </Badge>
                      )}
                      {msg.abstained && (
                        <Badge variant="warning" className="text-[10px]">
                          Abstained
                        </Badge>
                      )}
                      {msg.runId && (
                        <button
                          type="button"
                          onClick={() => onSelectRun(msg.runId!)}
                          className="text-[10px] font-medium text-blue-600 hover:underline"
                        >
                          View Trace
                        </button>
                      )}
                      {msg.pendingApprovalId && (
                        <Button
                          size="xs"
                          variant="default"
                          onClick={() => onOpenApproval(msg.pendingApprovalId!)}
                        >
                          Review Approval
                        </Button>
                      )}
                    </div>
                  )}

                  {!isUser && hasCitations && (
                    <div className="mt-2 border-t border-slate-200/80 pt-1.5">
                      <button
                        type="button"
                        onClick={() => toggleCitations(msg.id)}
                        className="flex items-center gap-1 text-[11px] font-medium text-slate-600 transition-colors hover:text-slate-900"
                      >
                        {isExpanded ? (
                          <ChevronDown className="h-3 w-3 transition-transform duration-200" />
                        ) : (
                          <ChevronRight className="h-3 w-3 transition-transform duration-200" />
                        )}
                        Policy Citations ({msg.citations!.length})
                      </button>
                      {isExpanded && (
                        <ul className="mt-1 space-y-1 pl-4 font-mono text-[11px] text-slate-600 transition-opacity duration-200">
                          {msg.citations!.map((cit) => (
                            <li key={cit} className="list-disc">
                              {cit}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
      </CardContent>

      <form onSubmit={handleSubmit} className="flex gap-2 border-t border-slate-100 p-3">
        <input
          id="chat-input"
          name="chat-input"
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Type a message or order ID (e.g. Refund ORD-1005)..."
          className="flex-1 rounded-md border border-slate-200/80 bg-white/60 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-500 focus:border-slate-400 focus:outline-none"
          disabled={loading}
        />
        <Button type="submit" size="sm" disabled={loading || !input.trim()}>
          <Send className="h-3.5 w-3.5" />
          {loading ? "Sending..." : "Send"}
        </Button>
      </form>
    </Card>
  );
}
