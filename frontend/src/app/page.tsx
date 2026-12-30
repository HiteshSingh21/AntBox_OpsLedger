"use client";

import * as React from "react";
import { ApprovalModal } from "@/components/ApprovalModal";
import { BottomTables } from "@/components/BottomTables";
import { ChatWorkspace, type ChatMessage } from "@/components/ChatWorkspace";
import { HeroSection } from "@/components/HeroSection";
import { StatusBar } from "@/components/StatusBar";
import { TracePanel } from "@/components/TracePanel";
import {
  api,
  type ApprovalRecord,
  type OrderRecord,
  type RefundRecord,
  type TraceResponse,
} from "@/lib/api";

export default function OpsLedgerDashboard() {
  const [online, setOnline] = React.useState(false);
  const [chaosEnabled, setChaosEnabled] = React.useState(false);
  const [chaosLoading, setChaosLoading] = React.useState(false);

  const [orders, setOrders] = React.useState<OrderRecord[]>([]);
  const [refunds, setRefunds] = React.useState<RefundRecord[]>([]);
  const [pendingApprovals, setPendingApprovals] = React.useState<ApprovalRecord[]>([]);

  const [conversationId, setConversationId] = React.useState<string | null>(null);
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [chatLoading, setChatLoading] = React.useState(false);

  const [activeTrace, setActiveTrace] = React.useState<TraceResponse | null>(null);
  const [traceLoading, setTraceLoading] = React.useState(false);

  const [modalOpen, setModalOpen] = React.useState(false);
  const [selectedApproval, setSelectedApproval] = React.useState<ApprovalRecord | null>(null);
  const [approvalSubmitting, setApprovalSubmitting] = React.useState(false);

  const [errorBanner, setErrorBanner] = React.useState<string | null>(null);

  const refreshData = React.useCallback(async () => {
    try {
      const [healthRes, ordersRes, refundsRes, pendingRes] = await Promise.all([
        api.health(),
        api.listOrders(),
        api.listRefunds(),
        api.listApprovals("pending"),
      ]);
      setOnline(healthRes.status === "ok");
      setOrders(ordersRes);
      setRefunds(refundsRes);
      setPendingApprovals(pendingRes);
      setErrorBanner(null);
    } catch (err) {
      setOnline(false);
      setErrorBanner(err instanceof Error ? err.message : "Failed to connect to backend API.");
    }
  }, []);

  React.useEffect(() => {
    void refreshData();
  }, [refreshData]);

  const loadTrace = React.useCallback(async (runId: string) => {
    setTraceLoading(true);
    try {
      const trace = await api.getTrace(runId);
      setActiveTrace(trace);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load trace.");
    } finally {
      setTraceLoading(false);
    }
  }, []);

  const openApprovalById = React.useCallback(async (approvalId: string) => {
    try {
      const all = await api.listApprovals();
      const found = all.find((a) => a.approval_id === approvalId) ?? null;
      if (found) {
        setSelectedApproval(found);
        setModalOpen(true);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load approval.");
    }
  }, []);

  const handleToggleChaos = async () => {
    setChaosLoading(true);
    try {
      const res = await api.toggleChaos();
      setChaosEnabled(res.enabled);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to toggle Chaos Mode.");
    } finally {
      setChaosLoading(false);
    }
  };

  const handleSendMessage = async (text: string) => {
    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: "user",
      content: text,
    };
    setMessages((prev) => [...prev, userMsg]);
    setChatLoading(true);

    try {
      const res = await api.sendChat({
        conversation_id: conversationId,
        message: text,
      });
      setConversationId(res.conversation_id);
      const assistantMsg: ChatMessage = {
        id: res.run_id,
        role: "assistant",
        content: res.reply,
        citations: res.citations,
        stage: res.stage,
        runId: res.run_id,
        injectionBlocked: res.injection_blocked,
        abstained: res.abstained,
        pendingApprovalId: res.pending_approval_id,
      };
      setMessages((prev) => [...prev, assistantMsg]);
      await Promise.all([loadTrace(res.run_id), refreshData()]);

      if (res.pending_approval_id) {
        await openApprovalById(res.pending_approval_id);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Chat request failed.");
    } finally {
      setChatLoading(false);
    }
  };

  const handleApprove = async (approvalId: string, reviewer: string) => {
    setApprovalSubmitting(true);
    try {
      await api.approveRequest(approvalId, reviewer);
      setModalOpen(false);
      await refreshData();
      if (conversationId) {
        await handleSendMessage("execute refund");
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setApprovalSubmitting(false);
    }
  };

  const handleReject = async (approvalId: string, reviewer: string, reason: string) => {
    setApprovalSubmitting(true);
    try {
      await api.rejectRequest(approvalId, reviewer, reason);
      setModalOpen(false);
      await refreshData();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Rejection failed.");
    } finally {
      setApprovalSubmitting(false);
    }
  };

  const handleNewConversation = () => {
    setConversationId(null);
    setMessages([]);
    setActiveTrace(null);
  };

  const failuresCount = orders.filter((o) => o.fraud_flagged).length;

  return (
    <div className="min-h-screen">
      <StatusBar
        online={online}
        chaosEnabled={chaosEnabled}
        chaosLoading={chaosLoading}
        onToggleChaos={handleToggleChaos}
        ordersCount={orders.length}
        pendingApprovalsCount={pendingApprovals.length}
        failuresCount={failuresCount}
      />

      <HeroSection />

      <main id="workspace" className="mx-auto max-w-7xl scroll-mt-20 space-y-4 px-4 pb-12 pt-4">
        {errorBanner && (
          <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {errorBanner}
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <ChatWorkspace
            conversationId={conversationId}
            messages={messages}
            loading={chatLoading}
            onSendMessage={handleSendMessage}
            onSelectRun={loadTrace}
            onOpenApproval={openApprovalById}
            onNewConversation={handleNewConversation}
          />
          <TracePanel trace={activeTrace} loading={traceLoading} />
        </div>

        <BottomTables orders={orders} refunds={refunds} />
      </main>

      <ApprovalModal
        open={modalOpen}
        onOpenChange={setModalOpen}
        approval={selectedApproval}
        submitting={approvalSubmitting}
        onApprove={handleApprove}
        onReject={handleReject}
      />
    </div>
  );
}
