"use client";

import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { ApprovalRecord } from "@/lib/api";

interface ApprovalModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  approval: ApprovalRecord | null;
  submitting: boolean;
  onApprove: (approvalId: string, reviewer: string) => void;
  onReject: (approvalId: string, reviewer: string, reason: string) => void;
}

export function ApprovalModal({
  open,
  onOpenChange,
  approval,
  submitting,
  onApprove,
  onReject,
}: ApprovalModalProps) {
  const [reviewer, setReviewer] = React.useState("ops.lead@opsledger.io");
  const [reason, setReason] = React.useState("Verified against policy");

  if (!approval) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogHeader>
        <DialogTitle>Human Approval Required</DialogTitle>
        <DialogDescription>
          Review and authorize or reject this refund request before execution.
        </DialogDescription>
      </DialogHeader>

      <div className="mt-3 space-y-2.5 text-xs">
        <div className="grid grid-cols-2 gap-2 rounded-md border border-slate-200 bg-slate-50 p-3">
          <div>
            <span className="text-slate-500">Approval ID</span>
            <p className="font-mono font-semibold text-slate-900">{approval.approval_id}</p>
          </div>
          <div>
            <span className="text-slate-500">Order ID</span>
            <p className="font-mono font-semibold text-slate-900">{approval.order_id}</p>
          </div>
          <div>
            <span className="text-slate-500">Requested Amount</span>
            <p className="font-mono font-semibold tabular-nums text-slate-900">${approval.requested_amount}</p>
          </div>
          <div>
            <span className="text-slate-500">Current Status</span>
            <div>
              <Badge variant={approval.status === "pending" ? "warning" : "secondary"}>
                {approval.status}
              </Badge>
            </div>
          </div>
        </div>

        <div>
          <label htmlFor="approval-reviewer" className="mb-1 block font-medium text-slate-700">
            Reviewer Identity
          </label>
          <input
            id="approval-reviewer"
            name="approval-reviewer"
            type="text"
            value={reviewer}
            onChange={(e) => setReviewer(e.target.value)}
            className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs focus:border-slate-400 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="approval-reason" className="mb-1 block font-medium text-slate-700">
            Notes / Rejection Reason
          </label>
          <input
            id="approval-reason"
            name="approval-reason"
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs focus:border-slate-400 focus:outline-none"
          />
        </div>
      </div>

      <DialogFooter>
        <Button variant="outline" size="sm" onClick={() => onOpenChange(false)} disabled={submitting}>
          Cancel
        </Button>
        <Button
          variant="destructive"
          size="sm"
          disabled={submitting || !reviewer.trim()}
          onClick={() => onReject(approval.approval_id, reviewer.trim(), reason.trim())}
        >
          Reject
        </Button>
        <Button
          variant="default"
          size="sm"
          disabled={submitting || !reviewer.trim()}
          onClick={() => onApprove(approval.approval_id, reviewer.trim())}
        >
          {submitting ? "Processing..." : "Approve"}
        </Button>
      </DialogFooter>
    </Dialog>
  );
}
