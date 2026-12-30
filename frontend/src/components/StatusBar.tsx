"use client";

import { Activity, AlertTriangle, CheckCircle2, Flame, ShieldAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface StatusBarProps {
  online: boolean;
  chaosEnabled: boolean;
  chaosLoading: boolean;
  onToggleChaos: () => void;
  ordersCount: number;
  pendingApprovalsCount: number;
  failuresCount: number;
}

export function StatusBar({
  online,
  chaosEnabled,
  chaosLoading,
  onToggleChaos,
  ordersCount,
  pendingApprovalsCount,
  failuresCount,
}: StatusBarProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-slate-900 text-xs font-bold text-white">
              OL
            </div>
            <div>
              <h1 className="text-sm font-semibold leading-none tracking-tight text-slate-900">OpsLedger</h1>
              <p className="text-[11px] text-slate-500">Refund & Policy Operations Console</p>
            </div>
          </div>

          <Badge variant={online ? "success" : "destructive"} className="gap-1">
            {online ? <CheckCircle2 className="h-3 w-3" /> : <AlertTriangle className="h-3 w-3" />}
            {online ? "System Online" : "Offline"}
          </Badge>
        </div>

        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          <div className="flex items-center gap-3 rounded-md border border-slate-200/90 bg-slate-50/80 px-3 py-1 text-xs tabular-nums">
            <span className="flex items-center gap-1 text-slate-600">
              <Activity className="h-3.5 w-3.5 text-slate-500" />
              Orders: <strong className="font-mono text-slate-900">{ordersCount}</strong>
            </span>
            <span className="text-slate-300">|</span>
            <span className="text-slate-600">
              Pending Approvals:{" "}
              <strong className={`font-mono ${pendingApprovalsCount > 0 ? "text-amber-700" : "text-slate-900"}`}>
                {pendingApprovalsCount}
              </strong>
            </span>
            <span className="text-slate-300">|</span>
            <span className="flex items-center gap-1 text-slate-600">
              <ShieldAlert className="h-3.5 w-3.5 text-red-500" />
              Failures/Flags:{" "}
              <strong className={`font-mono ${failuresCount > 0 ? "text-red-700" : "text-slate-900"}`}>
                {failuresCount}
              </strong>
            </span>
          </div>

          <Button
            size="sm"
            variant={chaosEnabled ? "destructive" : "outline"}
            onClick={onToggleChaos}
            disabled={chaosLoading}
            className="gap-1.5 transition-all duration-200"
          >
            <Flame className="h-3.5 w-3.5" />
            Chaos Mode: {chaosEnabled ? "ON" : "OFF"}
          </Button>
        </div>
      </div>
    </header>
  );
}
