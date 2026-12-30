"""FastAPI REST routes for OpsLedger."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import AgentOrchestrator
from app.api.schemas import (
    ApproveRequest,
    ChaosToggleRequest,
    ChaosToggleResponse,
    ChatRequest,
    ChatResponse,
    CreateApprovalRequest,
    EligibilityRequest,
    RejectRequest,
)
from app.db.session import get_db
from app.models import Account, AgentRun, Approval, Order, Refund
from app.services.approval_service import (
    approve_request,
    create_pending_approval,
    reject_request,
)
from app.services.chaos_service import (
    BACKOFF_SECONDS,
    ChaosTemporaryError,
    MAX_RETRIES,
    lookup_order_with_retry,
    toggle_chaos_mode,
)
from app.tools.eligibility import EligibilityInput, evaluate_eligibility

router = APIRouter(prefix="/api", tags=["opsledger"])

_orchestrator = AgentOrchestrator()


def _serialize_order(order: Order, account: Account | None = None) -> dict[str, Any]:
    return {
        "order_id": order.order_id,
        "account_id": order.account_id,
        "customer_tier": account.tier if account is not None else None,
        "region": account.region if account is not None else None,
        "amount": str(order.amount),
        "currency": order.currency,
        "status": order.status,
        "is_defective": order.is_defective,
        "fraud_flagged": order.fraud_flagged,
        "customer_notes": order.customer_notes,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
    }


def _serialize_approval(approval: Approval) -> dict[str, Any]:
    return {
        "approval_id": approval.approval_id,
        "order_id": approval.order_id,
        "requested_amount": str(approval.requested_amount),
        "status": approval.status,
        "approved_by": approval.approved_by,
        "created_at": approval.created_at.isoformat() if approval.created_at else None,
        "resolved_at": approval.resolved_at.isoformat() if approval.resolved_at else None,
    }


def _serialize_refund(refund: Refund) -> dict[str, Any]:
    return {
        "refund_id": refund.refund_id,
        "order_id": refund.order_id,
        "amount": str(refund.amount),
        "status": refund.status,
        "idempotency_key": refund.idempotency_key,
        "approval_id": refund.approval_id,
        "created_at": refund.created_at.isoformat() if refund.created_at else None,
    }


@router.post("/chat", response_model=ChatResponse)
def chat_endpoint(payload: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    """Process a conversation turn through the explicit state-machine orchestrator."""
    result = _orchestrator.handle_message(
        db,
        conversation_id=payload.conversation_id,
        user_message=payload.message,
        idempotency_key=payload.idempotency_key,
    )
    return ChatResponse(**result.to_dict())


@router.get("/orders")
def list_orders(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """List all orders with their account tier and region."""
    rows = db.execute(
        select(Order, Account)
        .join(Account, Order.account_id == Account.account_id)
        .order_by(Order.created_at.desc())
    ).all()
    return [_serialize_order(order, account) for order, account in rows]


@router.get("/orders/{order_id}")
def get_order_detail(order_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single order (uses Chaos Mode retry policy for ORD-CHAOS-001)."""
    try:
        lookup, retries, errors = lookup_order_with_retry(db, order_id)
    except ChaosTemporaryError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if not lookup.found:
        raise HTTPException(status_code=404, detail=f"Order '{order_id}' not found.")

    return {
        **lookup.model_dump(),
        "retries": retries,
        "transient_errors": errors,
    }


@router.post("/eligibility")
def check_eligibility_endpoint(
    payload: EligibilityRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run deterministic refund eligibility evaluation for an order."""
    result = evaluate_eligibility(
        db,
        EligibilityInput(order_id=payload.order_id, reason=payload.reason),
    )
    data = result.model_dump()
    data["refundable_amount"] = str(result.refundable_amount)
    data["restocking_fee"] = str(result.restocking_fee)
    return data


@router.get("/approvals")
def list_approvals(
    status: str | None = None,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List approval requests, optionally filtered by status."""
    stmt = select(Approval).order_by(Approval.created_at.desc())
    if status:
        stmt = stmt.where(Approval.status == status)
    rows = db.execute(stmt).scalars().all()
    return [_serialize_approval(a) for a in rows]


@router.post("/approvals")
def create_approval_endpoint(
    payload: CreateApprovalRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a pending human approval request."""
    try:
        approval = create_pending_approval(
            db,
            order_id=payload.order_id,
            requested_amount=payload.requested_amount,
            actor=payload.actor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _serialize_approval(approval)


@router.post("/approvals/{approval_id}/approve")
def approve_endpoint(
    approval_id: str,
    payload: ApproveRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Approve a pending approval request."""
    try:
        approval = approve_request(
            db,
            approval_id=approval_id,
            approved_by=payload.approved_by,
            verified=payload.verified,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _serialize_approval(approval)


@router.post("/approvals/{approval_id}/reject")
def reject_endpoint(
    approval_id: str,
    payload: RejectRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Reject a pending approval request."""
    try:
        approval = reject_request(
            db,
            approval_id=approval_id,
            rejected_by=payload.rejected_by,
            reason=payload.reason,
            verified=payload.verified,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _serialize_approval(approval)


@router.get("/refunds")
def list_refunds(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """List all refunds ordered newest first."""
    rows = db.execute(select(Refund).order_by(Refund.created_at.desc())).scalars().all()
    return [_serialize_refund(r) for r in rows]


@router.get("/traces/{run_id}")
def get_trace(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a persisted agent run trace by run_id."""
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Trace '{run_id}' not found.")
    return {
        "run_id": run.run_id,
        "conversation_id": run.conversation_id,
        "status": run.status,
        "step_count": run.step_count,
        "duration_ms": run.duration_ms,
        "trace": run.trace_json,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


@router.post("/chaos/toggle", response_model=ChaosToggleResponse)
def chaos_toggle_endpoint(payload: ChaosToggleRequest | None = None) -> ChaosToggleResponse:
    """Toggle global Chaos Mode on or off."""
    enabled = toggle_chaos_mode(payload.enabled if payload is not None else None)
    return ChaosToggleResponse(
        enabled=enabled,
        max_retries=MAX_RETRIES,
        backoff_seconds=list(BACKOFF_SECONDS),
    )
