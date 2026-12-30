"use client";

import { Clock, Cpu, FileText, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { TraceResponse } from "@/lib/api";

interface TracePanelProps {
  trace: TraceResponse | null;
  loading: boolean;
}

export function TracePanel({ trace, loading }: TracePanelProps) {
  return (
    <Card className="flex h-[560px] flex-col">
      <CardHeader>
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-slate-600" />
          <CardTitle>Execution Trace Panel</CardTitle>
        </div>
        {trace && (
          <div className="flex items-center gap-1.5">
            <Badge variant="outline" className="font-mono text-[10px]">
              {trace.run_id}
            </Badge>
            <Badge
              variant={
                trace.status === "completed"
                  ? "success"
                  : trace.status === "blocked" || trace.status === "escalated"
                  ? "destructive"
                  : "secondary"
              }
              className="text-[10px]"
            >
              {trace.status}
            </Badge>
            <Badge variant="secondary" className="gap-1 font-mono text-[10px]">
              <Clock className="h-2.5 w-2.5" />
              Total: {trace.duration_ms ?? 0}ms
            </Badge>
          </div>
        )}
      </CardHeader>

      <CardContent className="flex-1 space-y-2.5 overflow-y-auto p-4">
        {loading ? (
          <div className="flex h-full items-center justify-center text-xs text-slate-500">
            Loading execution trace...
          </div>
        ) : !trace ? (
          <div className="flex h-full flex-col items-center justify-center text-center text-xs text-slate-500">
            <p className="font-medium text-slate-700">No trace selected</p>
            <p className="mt-1 max-w-xs">
              Send a message in the Support Chat Workspace to inspect step-by-step tool calls,
              retrieved chunks, retries, and timings.
            </p>
          </div>
        ) : (
          trace.trace.map((step) => (
            <div
              key={`${trace.run_id}-${step.step}`}
              className="rounded-md border border-slate-200/90 bg-slate-50/70 p-2.5 text-xs transition-all duration-150 hover:border-slate-300 hover:bg-white"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <Badge variant="default" className="text-[10px]">
                    Step {step.step}
                  </Badge>
                  <span className="font-semibold text-slate-900">{step.event}</span>
                  {step.tool && (
                    <Badge variant="info" className="font-mono text-[10px]">
                      {step.tool}
                    </Badge>
                  )}
                </div>

                <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                  {(step.retries ?? 0) > 0 && (
                    <Badge variant="warning" className="gap-1 text-[10px]">
                      <RefreshCw className="h-2.5 w-2.5" /> {step.retries} retries
                    </Badge>
                  )}
                  <Badge variant="outline" className="gap-1 font-mono text-[10px]">
                    <Clock className="h-2.5 w-2.5" />
                    {step.duration_ms ?? 0}ms
                  </Badge>
                </div>
              </div>

              {step.message && (
                <p className="mt-1.5 break-words text-[11px] text-slate-600">{step.message}</p>
              )}

              {step.args && (
                <div className="mt-1.5">
                  <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                    Args
                  </span>
                  <pre className="mt-0.5 overflow-x-auto rounded bg-slate-900 p-2 font-mono text-[10px] text-slate-100">
                    {JSON.stringify(step.args, null, 2)}
                  </pre>
                </div>
              )}

              {step.result && (
                <div className="mt-1.5">
                  <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                    Result
                  </span>
                  <pre className="mt-0.5 overflow-x-auto rounded bg-white p-2 font-mono text-[10px] text-slate-800 border border-slate-200">
                    {JSON.stringify(step.result, null, 2)}
                  </pre>
                </div>
              )}

              {step.chunks && step.chunks.length > 0 && (
                <div className="mt-1.5 space-y-1">
                  <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                    <FileText className="h-3 w-3" /> Retrieved Chunks
                  </span>
                  {step.chunks.map((chunk, idx) => (
                    <div
                      key={chunk.chunk_id ?? idx}
                      className="rounded border border-slate-200 bg-white p-2 text-[11px]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-slate-800">
                          {chunk.citation ?? `${chunk.document_id} §${chunk.section}`}
                        </span>
                        <Badge variant="outline" className="font-mono text-[10px]">
                          score: {chunk.score ?? 0}
                        </Badge>
                      </div>
                      {chunk.text && (
                        <p className="mt-1 line-clamp-2 text-slate-600">{chunk.text}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </CardContent>
    </Card>
  );
}
