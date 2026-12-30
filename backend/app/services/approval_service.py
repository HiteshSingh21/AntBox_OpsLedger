"""Human-in-the-loop approval workflow service."""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Approval, Order
from app.services.audit_service import record_audit_log

TWO_PLACES = Decimal("0.01")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _quantize(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def create_pending_approval(
    db: Session,
    *,
    order_id: str,
    requested_amount: Decimal,
    actor: str = "agent",
    approval_id: str | None = None,
) -> Approval:
    """Create a pending approval record for an order refund."""
    order = db.get(Order, order_id)
    if order is None:
        raise ValueError(f"Order '{order_id}' does not exist.")

    amount = _quantize(requested_amount)
    if amount <= Decimal("0.00"):
        raise ValueError("Requested approval amount must be greater than 0.00.")

    approval = Approval(
        approval_id=approval_id or f"APR-{uuid4().hex[:12].upper()}",
        order_id=order_id,
        requested_amount=amount,
        status="pending",
        approved_by=None,
        created_at=_utcnow(),
        resolved_at=None,
    )
    db.add(approval)
    db.flush()

    record_audit_log(
        db,
        order_id=order_id,
        action="approval_created",
        actor=actor,
        details={
            "approval_id": approval.approval_id,
            "requested_amount": str(amount),
            "status": "pending",
        },
        commit=False,
    )
    db.commit()
    db.refresh(approval)
    return approval


def approve_request(
    db: Session,
    *,
    approval_id: str,
    approved_by: str,
    verified: bool = True,
) -> Approval:
    """Approve a pending approval request after authenticated/verified review."""
    if not verified:
        raise PermissionError("Approval action requires an authenticated, verified reviewer.")
    reviewer = approved_by.strip()
    if not reviewer:
        raise ValueError("approved_by must be a non-empty authenticated identity.")

    approval = db.get(Approval, approval_id)
    if approval is None:
        raise ValueError(f"Approval '{approval_id}' not found.")
    if approval.status != "pending":
        raise ValueError(
            f"Approval '{approval_id}' cannot be approved from status '{approval.status}'."
        )

    approval.status = "approved"
    approval.approved_by = reviewer
    approval.resolved_at = _utcnow()

    record_audit_log(
        db,
        order_id=approval.order_id,
        action="approval_approved",
        actor=reviewer,
        details={
            "approval_id": approval.approval_id,
            "requested_amount": str(approval.requested_amount),
            "status": "approved",
        },
        commit=False,
    )
    db.commit()
    db.refresh(approval)
    return approval


def reject_request(
    db: Session,
    *,
    approval_id: str,
    rejected_by: str,
    reason: str | None = None,
    verified: bool = True,
) -> Approval:
    """Reject a pending approval request."""
    if not verified:
        raise PermissionError("Rejection action requires an authenticated, verified reviewer.")
    reviewer = rejected_by.strip()
    if not reviewer:
        raise ValueError("rejected_by must be a non-empty authenticated identity.")

    approval = db.get(Approval, approval_id)
    if approval is None:
        raise ValueError(f"Approval '{approval_id}' not found.")
    if approval.status != "pending":
        raise ValueError(
            f"Approval '{approval_id}' cannot be rejected from status '{approval.status}'."
        )

    approval.status = "rejected"
    approval.approved_by = reviewer
    approval.resolved_at = _utcnow()

    record_audit_log(
        db,
        order_id=approval.order_id,
        action="approval_rejected",
        actor=reviewer,
        details={
            "approval_id": approval.approval_id,
            "requested_amount": str(approval.requested_amount),
            "status": "rejected",
            "reason": reason or "",
        },
        commit=False,
    )
    db.commit()
    db.refresh(approval)
    return approval


def get_approval(db: Session, approval_id: str) -> Approval | None:
    """Fetch a single approval record by ID."""
    return db.get(Approval, approval_id)


def get_approvals_for_order(db: Session, order_id: str) -> list[Approval]:
    """List all approvals for a given order, newest first."""
    return list(
        db.execute(
            select(Approval)
            .where(Approval.order_id == order_id)
            .order_by(Approval.created_at.desc())
        ).scalars().all()
    )
