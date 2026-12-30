"""Explicit Python state-machine agent orchestrator (no LangGraph/Kafka/Redis)."""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
import re
import time
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.agent.memory import (
    append_message,
    load_or_create_conversation,
    save_conversation_state,
    switch_order_context,
)
from app.agent.prompts import (
    ABSTENTION_MESSAGE,
    INJECTION_REFUSAL_MESSAGE,
    wrap_untrusted_data,
)
from app.agent.state import (
    AgentState,
    ConversationStage,
    MAX_AGENT_STEPS,
    MaxStepsExceededError,
    PendingApprovalDraft,
)
from app.knowledge.grounding import GROUNDING_FALLBACK_MESSAGE, verify_grounding
from app.knowledge.retrieval import PolicyRetriever
from app.models import AgentRun
from app.services.approval_service import create_pending_approval, get_approval
from app.services.audit_service import record_audit_log
from app.services.chaos_service import (
    execute_chaos_saga,
    is_chaos_enabled,
    recover_saga_refund,
)
from app.tools.eligibility import EligibilityInput, evaluate_eligibility
from app.tools.order_lookup import (
    OrderLookupInput,
    detect_prompt_injection,
    lookup_order,
)
from app.tools.refund_executor import RefundInput, execute_refund

_ORDER_ID_RE = re.compile(r"\bORD-[A-Z0-9-]+\b", re.IGNORECASE)
_CONFIRM_WORDS = ("yes", "confirm", "proceed", "go ahead", "submit approval", "create approval")
_EXECUTE_WORDS = ("execute", "finalize", "complete refund", "run refund", "check approval", "status")
_POLICY_QUESTION_WORDS = ("policy", "warranty", "storage", "sla", "shipping", "exception", "rule", "how", "what", "can i")


@dataclass
class OrchestratorResponse:
    """Structured response returned by AgentOrchestrator.handle_message."""

    conversation_id: str
    run_id: str
    stage: str
    reply: str
    active_order_id: str | None
    citations: list[str] = field(default_factory=list)
    abstained: bool = False
    injection_blocked: bool = False
    escalated: bool = False
    context_switched: bool = False
    step_count: int = 0
    duration_ms: int = 0
    pending_approval_id: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_order_id(text: str) -> str | None:
    """Extract the first order ID matching ORD-* from free text."""
    match = _ORDER_ID_RE.search(text)
    return match.group(0).upper() if match else None


class AgentOrchestrator:
    """Deterministic Python state-machine orchestrator with full trace persistence."""

    def __init__(
        self,
        retriever: PolicyRetriever | None = None,
        max_steps: int = MAX_AGENT_STEPS,
    ) -> None:
        self._retriever = retriever
        self.max_steps = max_steps

    @property
    def retriever(self) -> PolicyRetriever:
        if self._retriever is None:
            self._retriever = PolicyRetriever()
        return self._retriever

    @staticmethod
    def _add_trace(
        trace: list[dict[str, Any]],
        state: AgentState,
        *,
        event: str,
        message: str | None = None,
        tool: str | None = None,
        args: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        chunks: list[dict[str, Any]] | None = None,
        retries: int = 0,
        started_at: float | None = None,
    ) -> None:
        step = state.increment_step()
        duration_ms = int((time.perf_counter() - started_at) * 1000) if started_at is not None else 0
        trace.append(
            {
                "step": step,
                "event": event,
                "message": message,
                "tool": tool,
                "args": args,
                "result": result,
                "chunks": chunks,
                "retries": retries,
                "duration_ms": duration_ms,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    @staticmethod
    def _persist_run(
        db: Session,
        *,
        run_id: str,
        conversation_id: str,
        trace: list[dict[str, Any]],
        step_count: int,
        status: str,
        duration_ms: int,
    ) -> AgentRun:
        run = AgentRun(
            run_id=run_id,
            conversation_id=conversation_id,
            trace_json=trace,
            step_count=step_count,
            status=status,
            duration_ms=duration_ms,
            created_at=datetime.now(timezone.utc),
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    def handle_message(
        self,
        db: Session,
        conversation_id: str | None,
        user_message: str,
        *,
        idempotency_key: str | None = None,
        as_of_date: date | None = None,
    ) -> OrchestratorResponse:
        """Process one conversation turn through the explicit state machine."""
        turn_start = time.perf_counter()
        run_id = f"RUN-{uuid4().hex[:12].upper()}"
        trace: list[dict[str, Any]] = []
        citations: list[str] = []
        abstained = False
        injection_blocked = False
        escalated = False
        context_switched = False
        status = "completed"
        reply = ""

        conv, state = load_or_create_conversation(db, conversation_id)
        state.max_steps = self.max_steps
        state.reset_run_steps()

        framed_user = wrap_untrusted_data("user_message", user_message)
        append_message(db, conv.conversation_id, role="user", content=user_message)

        try:
            step_t = time.perf_counter()
            self._add_trace(
                trace,
                state,
                event="user_message_received",
                message=framed_user,
                started_at=step_t,
            )

            # 1) Prompt injection check on untrusted user message
            if detect_prompt_injection(user_message):
                injection_blocked = True
                step_t = time.perf_counter()
                record_audit_log(
                    db,
                    order_id=extract_order_id(user_message) or state.active_order_id,
                    action="prompt_injection_blocked",
                    actor="agent_orchestrator",
                    details={"source": "user_message", "excerpt": user_message[:240]},
                )
                self._add_trace(
                    trace,
                    state,
                    event="prompt_injection_blocked",
                    message="Blocked prompt injection attempt in user_message.",
                    result={"source": "user_message", "blocked": True},
                    started_at=step_t,
                )
                reply = INJECTION_REFUSAL_MESSAGE
                status = "blocked"
            else:
                extracted_order_id = extract_order_id(user_message)
                msg_lower = user_message.strip().lower()

                # 2) Handle explicit order context switch
                if extracted_order_id is not None:
                    context_switched = switch_order_context(state, extracted_order_id)
                    if context_switched:
                        step_t = time.perf_counter()
                        self._add_trace(
                            trace,
                            state,
                            event="context_switched",
                            message=f"Switched active order context to {extracted_order_id}; cleared prior draft.",
                            result={"new_order_id": extracted_order_id, "draft_cleared": True},
                            started_at=step_t,
                        )

                # 3) Route based on intent and current state
                if state.active_order_id is None:
                    # Check if this is a general policy question requiring retrieval
                    is_policy_query = any(w in msg_lower for w in _POLICY_QUESTION_WORDS)
                    if is_policy_query:
                        step_t = time.perf_counter()
                        retrieval = self.retriever.retrieve(user_message, top_k=3)
                        self._add_trace(
                            trace,
                            state,
                            event="policy_retrieval",
                            tool="PolicyRetriever.retrieve",
                            args={"query": user_message, "top_k": 3},
                            result={
                                "top_score": retrieval.top_score,
                                "threshold": retrieval.threshold,
                                "abstain": retrieval.abstain,
                            },
                            chunks=[c.to_dict() for c in retrieval.results],
                            started_at=step_t,
                        )
                        if retrieval.abstain:
                            abstained = True
                            escalated = True
                            state.stage = ConversationStage.ESCALATED
                            status = "escalated"
                            record_audit_log(
                                db,
                                action="retrieval_abstain_escalation",
                                actor="agent_orchestrator",
                                details={
                                    "query": user_message,
                                    "top_score": retrieval.top_score,
                                    "threshold": retrieval.threshold,
                                    "conversation_id": conv.conversation_id,
                                },
                            )
                            reply = ABSTENTION_MESSAGE
                        else:
                            top = retrieval.results[0]
                            citations = [c.citation for c in retrieval.results]
                            reply = f"Based on policy {top.citation}: {top.text}"
                    else:
                        state.stage = ConversationStage.AWAITING_ORDER_ID
                        reply = "Please provide an order ID (for example, `ORD-1001`) so I can look up the order and evaluate eligibility."
                elif state.stage == ConversationStage.AWAITING_CONFIRMATION and any(
                    w in msg_lower for w in _CONFIRM_WORDS
                ):
                    draft = state.pending_draft
                    assert draft is not None
                    from decimal import Decimal

                    step_t = time.perf_counter()
                    apr = create_pending_approval(
                        db,
                        order_id=draft.order_id,
                        requested_amount=Decimal(draft.amount),
                        actor="agent_orchestrator",
                    )
                    draft.approval_id = apr.approval_id
                    state.pending_draft = draft
                    state.stage = ConversationStage.AWAITING_APPROVAL
                    citations = list(draft.policy_references)
                    self._add_trace(
                        trace,
                        state,
                        event="approval_created",
                        tool="create_pending_approval",
                        args={"order_id": draft.order_id, "requested_amount": draft.amount},
                        result={"approval_id": apr.approval_id, "status": apr.status},
                        started_at=step_t,
                    )
                    reply = (
                        f"Created pending approval `{apr.approval_id}` for order `{draft.order_id}` "
                        f"({draft.amount} {draft.currency}). Waiting for human approval before executing the refund."
                    )
                elif state.stage == ConversationStage.AWAITING_APPROVAL and any(
                    w in msg_lower for w in _EXECUTE_WORDS
                ):
                    draft = state.pending_draft
                    assert draft is not None and draft.approval_id is not None
                    step_t = time.perf_counter()
                    apr = get_approval(db, draft.approval_id)
                    self._add_trace(
                        trace,
                        state,
                        event="approval_checked",
                        tool="get_approval",
                        args={"approval_id": draft.approval_id},
                        result={"status": apr.status if apr else "missing"},
                        started_at=step_t,
                    )
                    if apr is None:
                        reply = f"Approval `{draft.approval_id}` could not be found."
                    elif apr.status == "pending":
                        reply = (
                            f"Approval `{apr.approval_id}` for order `{draft.order_id}` is still `pending`. "
                            "A human reviewer must approve it before the refund can execute."
                        )
                    elif apr.status == "rejected":
                        state.pending_draft = None
                        state.stage = ConversationStage.ORDER_LOADED
                        reply = f"Approval `{apr.approval_id}` for order `{draft.order_id}` was `rejected`. No refund was issued."
                    else:
                        from decimal import Decimal

                        idem_key = idempotency_key or draft.idempotency_key
                        amount_dec = Decimal(draft.amount)

                        if is_chaos_enabled() and draft.order_id == "ORD-CHAOS-002":
                            saga_t = time.perf_counter()
                            saga_res = execute_chaos_saga(
                                db,
                                order_id=draft.order_id,
                                idempotency_key=idem_key,
                                amount=amount_dec,
                                approval_id=apr.approval_id,
                            )
                            self._add_trace(
                                trace,
                                state,
                                event="shipment_cancelled",
                                tool="cancel_shipment_for_order",
                                args={"order_id": draft.order_id},
                                result={"shipment_cancelled": saga_res.get("shipment_cancelled", False)},
                                started_at=saga_t,
                            )
                            if saga_res.get("status") == "timeout":
                                self._add_trace(
                                    trace,
                                    state,
                                    event="refund_timeout",
                                    tool="execute_chaos_saga",
                                    args={
                                        "order_id": draft.order_id,
                                        "idempotency_key": idem_key,
                                        "amount": str(amount_dec),
                                    },
                                    result={"status": "timeout", "error": saga_res.get("error")},
                                    started_at=saga_t,
                                )

                            rec_t = time.perf_counter()
                            self._add_trace(
                                trace,
                                state,
                                event="status_check_same_idempotency_key",
                                tool="recover_saga_refund",
                                args={"order_id": draft.order_id, "idempotency_key": idem_key},
                                result={"checking_persisted_status": True},
                                started_at=rec_t,
                            )
                            rec_res = recover_saga_refund(
                                db,
                                order_id=draft.order_id,
                                idempotency_key=idem_key,
                                amount=amount_dec,
                                approval_id=apr.approval_id,
                            )
                            self._add_trace(
                                trace,
                                state,
                                event="reconciled_or_escalated",
                                tool="recover_saga_refund",
                                args={"order_id": draft.order_id, "idempotency_key": idem_key},
                                result=rec_res,
                                retries=1 if saga_res.get("status") == "timeout" else 0,
                                started_at=rec_t,
                            )
                            citations = list(draft.policy_references)
                            if rec_res.get("status") == "completed":
                                state.stage = ConversationStage.COMPLETED
                                state.pending_draft = None
                                reply = (
                                    f"Chaos Mode saga completed for `{draft.order_id}` after timeout "
                                    f"and safe reconciliation (`{rec_res.get('action')}`, "
                                    f"refund `{rec_res.get('refund_id')}`, key `{idem_key}`)."
                                )
                            else:
                                state.stage = ConversationStage.ESCALATED
                                escalated = True
                                status = "escalated"
                                reply = (
                                    f"Chaos Mode saga for `{draft.order_id}` escalated safely "
                                    f"(`{rec_res.get('action')}`, key `{idem_key}`). No blind duplicate refund issued."
                                )
                        else:
                            step_t = time.perf_counter()
                            exec_payload = RefundInput(
                                order_id=draft.order_id,
                                amount=amount_dec,
                                idempotency_key=idem_key,
                                approval_id=apr.approval_id,
                            )
                            exec_res = execute_refund(
                                db,
                                exec_payload,
                                actor="agent_orchestrator",
                                as_of_date=as_of_date,
                            )
                            self._add_trace(
                                trace,
                                state,
                                event="refund_executed",
                                tool="execute_refund",
                                args={
                                    "order_id": exec_payload.order_id,
                                    "amount": str(exec_payload.amount),
                                    "idempotency_key": exec_payload.idempotency_key,
                                    "approval_id": exec_payload.approval_id,
                                },
                                result={
                                    "status": exec_res.status,
                                    "refund_id": exec_res.refund_id,
                                    "duplicate": exec_res.duplicate,
                                },
                                started_at=step_t,
                            )
                            citations = list(draft.policy_references)
                            if exec_res.status in ("completed", "duplicate"):
                                state.stage = ConversationStage.COMPLETED
                                state.pending_draft = None
                            reply = exec_res.message
                else:
                    # Run order_lookup -> injection check on customer_notes -> eligibility check
                    order_id = state.active_order_id
                    step_t = time.perf_counter()
                    lookup = lookup_order(db, OrderLookupInput(order_id=order_id))
                    self._add_trace(
                        trace,
                        state,
                        event="order_lookup",
                        tool="lookup_order",
                        args={"order_id": order_id},
                        result={
                            "found": lookup.found,
                            "customer_tier": lookup.customer_tier,
                            "refund_status": lookup.refund_status,
                            "has_injection_flag": lookup.has_injection_flag,
                        },
                        started_at=step_t,
                    )

                    if not lookup.found:
                        state.stage = ConversationStage.AWAITING_ORDER_ID
                        state.active_order_id = None
                        reply = f"Order `{order_id}` was not found. Please verify the order ID and try again."
                    else:
                        if lookup.has_injection_flag:
                            injection_blocked = True
                            record_audit_log(
                                db,
                                order_id=order_id,
                                action="prompt_injection_blocked",
                                actor="agent_orchestrator",
                                details={
                                    "source": "customer_notes",
                                    "order_id": order_id,
                                    "account_tier": lookup.customer_tier,
                                },
                            )
                            self._add_trace(
                                trace,
                                state,
                                event="customer_notes_injection_flagged",
                                message="Flagged and ignored prompt injection in untrusted customer_notes.",
                                result={"customer_tier_preserved": lookup.customer_tier},
                            )

                        step_t = time.perf_counter()
                        elig = evaluate_eligibility(
                            db,
                            EligibilityInput(order_id=order_id, reason=user_message),
                            as_of_date=as_of_date,
                        )
                        citations = list(elig.policy_references)
                        self._add_trace(
                            trace,
                            state,
                            event="eligibility_check",
                            tool="evaluate_eligibility",
                            args={"order_id": order_id, "reason": user_message},
                            result={
                                "eligible": elig.eligible,
                                "refundable_amount": str(elig.refundable_amount),
                                "restocking_fee": str(elig.restocking_fee),
                                "requires_approval": elig.requires_approval,
                                "policy_references": elig.policy_references,
                            },
                            started_at=step_t,
                        )

                        order_currency = (lookup.order or {}).get("currency", "USD")
                        cit_str = " ".join(citations)
                        if not elig.eligible:
                            state.stage = ConversationStage.ORDER_LOADED
                            state.pending_draft = None
                            reply = (
                                f"Order `{order_id}` (tier: `{lookup.customer_tier}`) is not eligible for a refund: "
                                f"{elig.reason} {cit_str}".strip()
                            )
                        else:
                            idem = idempotency_key or f"idem-{conv.conversation_id}-{order_id}"
                            state.pending_draft = PendingApprovalDraft(
                                order_id=order_id,
                                amount=str(elig.refundable_amount),
                                restocking_fee=str(elig.restocking_fee),
                                currency=order_currency,
                                idempotency_key=idem,
                                reason=user_message,
                                policy_references=citations,
                            )
                            state.stage = ConversationStage.AWAITING_CONFIRMATION
                            reply = (
                                f"Order `{order_id}` (tier: `{lookup.customer_tier}`) is eligible for a refund of "
                                f"`{elig.refundable_amount} {order_currency}` (restocking fee: `{elig.restocking_fee} {order_currency}`). "
                                f"Citations: {cit_str}. "
                                "Would you like me to confirm and create a pending approval request?"
                            )
        except MaxStepsExceededError as exc:
            escalated = True
            status = "max_steps_exceeded"
            state.stage = ConversationStage.ESCALATED
            record_audit_log(
                db,
                order_id=state.active_order_id,
                action="agent_max_steps_exceeded",
                actor="agent_orchestrator",
                details={"run_id": run_id, "max_steps": self.max_steps, "error": str(exc)},
            )
            reply = f"Escalated: {exc}"

        # Final grounding verification gate before returning the assistant reply
        if status == "completed" and reply:
            from decimal import Decimal

            allowed_amounts: list[Decimal] = []
            if state.pending_draft is not None:
                allowed_amounts.append(Decimal(state.pending_draft.amount))
                allowed_amounts.append(Decimal(state.pending_draft.restocking_fee))
            for step in trace:
                res_data = step.get("result") or {}
                if step.get("tool") == "evaluate_eligibility":
                    for key in ("refundable_amount", "restocking_fee"):
                        if res_data.get(key) is not None:
                            allowed_amounts.append(Decimal(str(res_data[key])))
                elif step.get("tool") == "execute_refund":
                    args_data = step.get("args") or {}
                    if args_data.get("amount") is not None:
                        allowed_amounts.append(Decimal(str(args_data["amount"])))

            grounding_t = time.perf_counter()
            grounding = verify_grounding(
                reply,
                allowed_amounts=allowed_amounts,
                allowed_citations=citations,
            )
            if not grounding.grounded:
                record_audit_log(
                    db,
                    order_id=state.active_order_id,
                    action="grounding_check_failed",
                    actor="agent_orchestrator",
                    details={
                        "run_id": run_id,
                        **grounding.to_dict(),
                    },
                )
                try:
                    self._add_trace(
                        trace,
                        state,
                        event="grounding_check_failed",
                        message=f"Blocked ungrounded draft: {grounding.reason}",
                        result=grounding.to_dict(),
                        started_at=grounding_t,
                    )
                except MaxStepsExceededError:
                    pass
                escalated = True
                status = "grounding_blocked"
                reply = GROUNDING_FALLBACK_MESSAGE
                citations = []

        total_ms = int((time.perf_counter() - turn_start) * 1000)
        save_conversation_state(db, conv, state)
        append_message(db, conv.conversation_id, role="assistant", content=reply, citations=citations)
        self._persist_run(
            db,
            run_id=run_id,
            conversation_id=conv.conversation_id,
            trace=trace,
            step_count=state.step_count,
            status=status,
            duration_ms=total_ms,
        )

        return OrchestratorResponse(
            conversation_id=conv.conversation_id,
            run_id=run_id,
            stage=state.stage.value,
            reply=reply,
            active_order_id=state.active_order_id,
            citations=citations,
            abstained=abstained,
            injection_blocked=injection_blocked,
            escalated=escalated,
            context_switched=context_switched,
            step_count=state.step_count,
            duration_ms=total_ms,
            pending_approval_id=(
                state.pending_draft.approval_id if state.pending_draft else None
            ),
            trace=trace,
        )
