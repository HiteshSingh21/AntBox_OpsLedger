"""Transactional, idempotent refund execution service."""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Approval, Order, Refund, RefundAttempt
from app.services.audit_service import record_audit_log
from app.tools.eligibility import EligibilityInput, evaluate_eligibility

TWO_PLACES = Decimal("0.01")


def _quantize(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class RefundInput(BaseModel):
    """Strictly typed input for executing a refund."""

    order_id: str
    amount: Decimal
    idempotency_key: str
    approval_id: str


class RefundOutput(BaseModel):
    """Result returned from refund execution."""

    status: str  # completed | duplicate | rejected | blocked
    refund_id: str | None = None
    order_id: str
    amount: Decimal
    idempotency_key: str
    approval_id: str
    duplicate: bool = False
    message: str


def _lock_order(db: Session, order_id: str) -> Order | None:
    """Fetch and row-lock an order (uses FOR UPDATE on PostgreSQL)."""
    stmt = select(Order).where(Order.order_id == order_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    return db.execute(stmt).scalar_one_or_none()


def execute_refund_transaction(
    db: Session,
    payload: RefundInput,
    *,
    actor: str = "refund_executor",
    as_of_date: date | None = None,
) -> RefundOutput:
    """Execute a refund atomically inside a single database transaction.

    Steps:
      1) Lock order row (with_for_update() on PostgreSQL)
      2) Validate approval exists, belongs to order, and status is 'approved'
      3) Check idempotency_key in refund_attempts (return original if completed;
         do not double-charge if pending/unknown)
      4) Check if a completed refund already exists in refunds for order_id
      5) Recalculate eligibility and verify amount matches backend calculation
      6) Insert refunds + refund_attempts + update orders.status + insert audit_logs
      7) Commit cleanly; catch IntegrityError to return a safe duplicate response.
    """
    requested_amount = _quantize(payload.amount)

    try:
        # 1) Lock order row
        order = _lock_order(db, payload.order_id)
        if order is None:
            return RefundOutput(
                status="rejected",
                order_id=payload.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                message=f"Order '{payload.order_id}' not found.",
            )

        # 2) Validate approval exists and status is 'approved'
        approval = db.get(Approval, payload.approval_id)
        if approval is None:
            return RefundOutput(
                status="rejected",
                order_id=payload.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                message=f"Approval '{payload.approval_id}' not found.",
            )
        if approval.order_id != payload.order_id:
            return RefundOutput(
                status="rejected",
                order_id=payload.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                message=f"Approval '{payload.approval_id}' does not belong to order '{payload.order_id}'.",
            )
        if approval.status != "approved":
            return RefundOutput(
                status="rejected",
                order_id=payload.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                message=f"Approval '{payload.approval_id}' is not approved (status='{approval.status}').",
            )

        # 3) Check idempotency_key in refund_attempts
        existing_attempt = db.execute(
            select(RefundAttempt).where(
                RefundAttempt.idempotency_key == payload.idempotency_key
            )
        ).scalar_one_or_none()
        if existing_attempt is not None:
            if existing_attempt.status in ("completed", "succeeded"):
                original_refund = db.execute(
                    select(Refund).where(
                        Refund.order_id == existing_attempt.order_id,
                        Refund.idempotency_key == payload.idempotency_key,
                    )
                ).scalar_one_or_none()
                return RefundOutput(
                    status="duplicate",
                    refund_id=original_refund.refund_id if original_refund else None,
                    order_id=existing_attempt.order_id,
                    amount=_quantize(original_refund.amount) if original_refund else requested_amount,
                    idempotency_key=payload.idempotency_key,
                    approval_id=payload.approval_id,
                    duplicate=True,
                    message="Idempotent replay: refund already completed for this idempotency key.",
                )
            return RefundOutput(
                status="blocked",
                order_id=existing_attempt.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                duplicate=True,
                message=(
                    f"Existing refund attempt with key '{payload.idempotency_key}' has status "
                    f"'{existing_attempt.status}'. Refusing to double-charge."
                ),
            )

        # 4) Check if a completed refund already exists for order_id
        existing_refund = db.execute(
            select(Refund).where(
                Refund.order_id == payload.order_id,
                Refund.status == "completed",
            )
        ).scalar_one_or_none()
        if existing_refund is not None:
            return RefundOutput(
                status="duplicate",
                refund_id=existing_refund.refund_id,
                order_id=payload.order_id,
                amount=_quantize(existing_refund.amount),
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                duplicate=True,
                message=f"Order '{payload.order_id}' already has a completed refund ({existing_refund.refund_id}).",
            )

        # 5) Recalculate eligibility and verify amount matches backend calculation
        eligibility = evaluate_eligibility(
            db,
            EligibilityInput(order_id=payload.order_id, reason="refund_execution"),
            as_of_date=as_of_date,
        )
        if not eligibility.eligible:
            return RefundOutput(
                status="rejected",
                order_id=payload.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                message=f"Order failed eligibility check: {eligibility.reason}",
            )

        expected_amount = _quantize(eligibility.refundable_amount)
        if requested_amount != expected_amount:
            return RefundOutput(
                status="rejected",
                order_id=payload.order_id,
                amount=requested_amount,
                idempotency_key=payload.idempotency_key,
                approval_id=payload.approval_id,
                message=(
                    f"Amount mismatch: requested {requested_amount} does not match "
                    f"calculated refundable amount {expected_amount}."
                ),
            )

        # 6) Insert refunds + refund_attempts + update orders.status + insert audit_logs
        now = datetime.now(timezone.utc)
        refund_id = f"REF-{uuid4().hex[:12].upper()}"
        attempt_id = f"ATT-{uuid4().hex[:12].upper()}"

        refund = Refund(
            refund_id=refund_id,
            order_id=payload.order_id,
            amount=expected_amount,
            status="completed",
            idempotency_key=payload.idempotency_key,
            approval_id=payload.approval_id,
            created_at=now,
        )
        attempt = RefundAttempt(
            attempt_id=attempt_id,
            order_id=payload.order_id,
            idempotency_key=payload.idempotency_key,
            status="completed",
            error_message=None,
            created_at=now,
        )
        order.status = "refunded"
        order.updated_at = now

        db.add(refund)
        db.add(attempt)
        db.flush()

        record_audit_log(
            db,
            order_id=payload.order_id,
            action="refund_completed",
            actor=actor,
            details={
                "refund_id": refund_id,
                "attempt_id": attempt_id,
                "amount": str(expected_amount),
                "idempotency_key": payload.idempotency_key,
                "approval_id": payload.approval_id,
                "policy_references": eligibility.policy_references,
            },
            commit=False,
        )

        # 7) Commit cleanly
        db.commit()

        return RefundOutput(
            status="completed",
            refund_id=refund_id,
            order_id=payload.order_id,
            amount=expected_amount,
            idempotency_key=payload.idempotency_key,
            approval_id=payload.approval_id,
            duplicate=False,
            message=f"Refund '{refund_id}' completed for {expected_amount} {order.currency}.",
        )
    except IntegrityError:
        db.rollback()
        return RefundOutput(
            status="duplicate",
            order_id=payload.order_id,
            amount=requested_amount,
            idempotency_key=payload.idempotency_key,
            approval_id=payload.approval_id,
            duplicate=True,
            message="Duplicate refund prevented by database integrity constraint.",
        )
