export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export interface OrderRecord {
  order_id: string;
  account_id: string;
  customer_tier: string | null;
  region: string | null;
  amount: string;
  currency: string;
  status: string;
  is_defective: boolean;
  fraud_flagged: boolean;
  customer_notes: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ApprovalRecord {
  approval_id: string;
  order_id: string;
  requested_amount: string;
  status: string;
  approved_by: string | null;
  created_at: string | null;
  resolved_at: string | null;
}

export interface RefundRecord {
  refund_id: string;
  order_id: string;
  amount: string;
  status: string;
  idempotency_key: string | null;
  approval_id: string | null;
  created_at: string | null;
}

export interface TraceChunk {
  chunk_id?: string;
  document_id?: string;
  section?: string;
  score?: number;
  citation?: string;
  text?: string;
}

export interface TraceStep {
  step: number;
  event: string;
  message?: string | null;
  tool?: string | null;
  args?: Record<string, unknown> | null;
  result?: Record<string, unknown> | null;
  chunks?: TraceChunk[] | null;
  retries?: number;
  duration_ms?: number;
  timestamp?: string;
}

export interface TraceResponse {
  run_id: string;
  conversation_id: string;
  status: string;
  step_count: number;
  duration_ms: number | null;
  trace: TraceStep[];
  created_at: string | null;
}

export interface ChatResponse {
  conversation_id: string;
  run_id: string;
  stage: string;
  reply: string;
  active_order_id: string | null;
  citations: string[];
  abstained: boolean;
  injection_blocked: boolean;
  escalated: boolean;
  context_switched: boolean;
  step_count: number;
  duration_ms: number;
  pending_approval_id: string | null;
  trace: TraceStep[];
}

export interface ChaosToggleResponse {
  enabled: boolean;
  max_retries: number;
  backoff_seconds: number[];
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(`API ${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => apiFetch<{ status: string; service: string }>("/health"),
  listOrders: () => apiFetch<OrderRecord[]>("/api/orders"),
  listRefunds: () => apiFetch<RefundRecord[]>("/api/refunds"),
  listApprovals: (status?: string) =>
    apiFetch<ApprovalRecord[]>(status ? `/api/approvals?status=${encodeURIComponent(status)}` : "/api/approvals"),
  sendChat: (payload: { conversation_id: string | null; message: string }) =>
    apiFetch<ChatResponse>("/api/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getTrace: (runId: string) => apiFetch<TraceResponse>(`/api/traces/${encodeURIComponent(runId)}`),
  toggleChaos: (enabled?: boolean) =>
    apiFetch<ChaosToggleResponse>("/api/chaos/toggle", {
      method: "POST",
      body: JSON.stringify(enabled === undefined ? {} : { enabled }),
    }),
  approveRequest: (approvalId: string, approvedBy: string) =>
    apiFetch<ApprovalRecord>(`/api/approvals/${encodeURIComponent(approvalId)}/approve`, {
      method: "POST",
      body: JSON.stringify({ approved_by: approvedBy, verified: true }),
    }),
  rejectRequest: (approvalId: string, rejectedBy: string, reason: string) =>
    apiFetch<ApprovalRecord>(`/api/approvals/${encodeURIComponent(approvalId)}/reject`, {
      method: "POST",
      body: JSON.stringify({ rejected_by: rejectedBy, reason, verified: true }),
    }),
};
