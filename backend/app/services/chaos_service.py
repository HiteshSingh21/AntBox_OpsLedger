"""Chaos Mode global toggle, deterministic failure simulation, and saga recovery."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
import os
import time
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, Refund, RefundAttempt, Shipment
from app.services.audit_service import record_audit_log
from app.tools.order_lookup import OrderLookupInput, OrderLookupOutput, lookup_order

MAX_RETRIES = 3
BACKOFF_SECONDS = [0.5, 1.0, 2.0]


class ChaosTemporaryError(RuntimeError):
    """Simulated transient HTTP 503 failure for ORD-CHAOS-001."""

    status_code = 503


class ChaosTimeoutError(TimeoutError):
    """Simulated refund gateway timeout for ORD-CHAOS-002."""


@dataclass
class _ChaosState:
    enabled: bool = field(
        default_factory=lambda: os.getenv("CHAOS_MODE", "false").lower() in ("1", "true", "yes")
    )
    lookup_attempts: dict[str, int] = field(default_factory=dict)
    refund_attempts: dict[str, int] = field(default_factory=dict)


_state = _ChaosState()


def is_chaos_enabled() -> bool:
    """Return current global Chaos Mode toggle."""
    return _state.enabled


def set_chaos_mode(enabled: bool) -> bool:
    """Explicitly enable or disable Chaos Mode and reset per-order counters."""
    _state.enabled = bool(enabled)
    reset_chaos_counters()
    return _state.enabled


def toggle_chaos_mode(enabled: bool | None = None) -> bool:
    """Toggle Chaos Mode (or set explicitly when `enabled` is provided)."""
    if enabled is None:
        return set_chaos_mode(not _state.enabled)
    return set_chaos_mode(enabled)


def reset_chaos_counters() -> None:
    """Reset deterministic failure counters (useful between tests and toggles)."""
    _state.lookup_attempts.clear()
    _state.refund_attempts.clear()


def _maybe_fail_order_lookup(order_id: str) -> None:
    if not _state.enabled or order_id != "ORD-CHAOS-001":
        return
    attempt = _state.lookup_attempts.get(order_id, 0) + 1
    _state.lookup_attempts[order_id] = attempt
    if attempt == 1:
        raise ChaosTemporaryError(
            f"Simulated HTTP 503 Service Unavailable for order {order_id} (attempt {attempt})."
        )


def _maybe_timeout_refund(order_id: str) -> None:
    if not _state.enabled or order_id != "ORD-CHAOS-002":
        return
    attempt = _state.refund_attempts.get(order_id, 0) + 1
    _state.refund_attempts[order_id] = attempt
    if attempt == 1:
        raise ChaosTimeoutError(
            f"Simulated refund gateway timeout for order {order_id} (attempt {attempt})."
        )


def lookup_order_with_retry(
    db: Session,
    order_id: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[OrderLookupOutput, int, list[str]]:
    """Look up an order with retry policy (MAX_RETRIES=3, BACKOFF_SECONDS=[0.5, 1.0, 2.0]).

    Returns (lookup_output, retry_count, errors_seen).
    """
    errors: list[str] = []
    retries = 0
    for attempt in range(MAX_RETRIES + 1):
        try:
            _maybe_fail_order_lookup(order_id)
            return lookup_order(db, OrderLookupInput(order_id=order_id)), retries, errors
        except ChaosTemporaryError as exc:
            errors.append(str(exc))
            if attempt >= MAX_RETRIES:
                raise
            delay = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
            sleep_fn(delay)
            retries += 1
    raise ChaosTemporaryError(f"Exceeded {MAX_RETRIES} retries for order {order_id}.")


def cancel_shipment_for_order(db: Session, order_id: str) -> Shipment | None:
    """Cancel the first shipment for an order (step 1 of ORD-CHAOS-002 saga)."""
    shipment = db.execute(
        select(Shipment).where(Shipment.order_id == order_id).limit(1)
    ).scalar_one_or_none()
    if shipment is None:
        return None
    if shipment.status != "cancelled":
        shipment.status = "cancelled"
        shipment.cancelled_at = datetime.now(timezone.utc)
        order = db.get(Order, order_id)
        if order is not None and order.status == "processing":
            order.status = "cancelled"
            order.updated_at = datetime.now(timezone.utc)
        record_audit_log(
            db,
            order_id=order_id,
            action="shipment_cancelled",
            actor="chaos_saga",
            details={"shipment_id": shipment.shipment_id},
            commit=False,
        )
        db.commit()
        db.refresh(shipment)
    return shipment


def execute_chaos_saga(
    db: Session,
    *,
    order_id: str,
    idempotency_key: str,
    amount: Decimal,
    approval_id: str | None = None,
) -> dict[str, Any]:
    """Run ORD-CHAOS-002 saga: cancel shipment, attempt refund, handle timeout safely."""
    shipment = cancel_shipment_for_order(db, order_id)

    try:
        _maybe_timeout_refund(order_id)
    except ChaosTimeoutError as exc:
        # Persist failed attempt so saga recovery can inspect it using the same idempotency_key.
        existing = db.execute(
            select(RefundAttempt).where(RefundAttempt.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                RefundAttempt(
                    attempt_id=f"ATT-{uuid4().hex[:12].upper()}",
                    order_id=order_id,
                    idempotency_key=idempotency_key,
                    status="failed",
                    error_message=str(exc),
                    created_at=datetime.now(timezone.utc),
                )
            )
            record_audit_log(
                db,
                order_id=order_id,
                action="chaos_refund_timeout",
                actor="chaos_saga",
                details={"idempotency_key": idempotency_key, "error": str(exc)},
                commit=False,
            )
            db.commit()
        return {
            "status": "timeout",
            "shipment_cancelled": shipment is not None and shipment.status == "cancelled",
            "idempotency_key": idempotency_key,
            "error": str(exc),
        }

    # Non-timeout path: record completed refund/attempt safely if not already completed.
    existing_refund = db.execute(
        select(Refund).where(Refund.order_id == order_id, Refund.status == "completed")
    ).scalar_one_or_none()
    if existing_refund is not None:
        return {
            "status": "completed",
            "shipment_cancelled": shipment is not None and shipment.status == "cancelled",
            "refund_id": existing_refund.refund_id,
            "idempotency_key": idempotency_key,
            "duplicate": True,
        }

    now = datetime.now(timezone.utc)
    refund_id = f"REF-{uuid4().hex[:12].upper()}"
    db.add(
        Refund(
            refund_id=refund_id,
            order_id=order_id,
            amount=amount,
            status="completed",
            idempotency_key=idempotency_key,
            approval_id=approval_id,
            created_at=now,
        )
    )
    existing_attempt = db.execute(
        select(RefundAttempt).where(RefundAttempt.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing_attempt is None:
        db.add(
            RefundAttempt(
                attempt_id=f"ATT-{uuid4().hex[:12].upper()}",
                order_id=order_id,
                idempotency_key=idempotency_key,
                status="completed",
                error_message=None,
                created_at=now,
            )
        )
    else:
        existing_attempt.status = "completed"
        existing_attempt.error_message = None

    order = db.get(Order, order_id)
    if order is not None:
        order.status = "refunded"
        order.updated_at = now
    record_audit_log(
        db,
        order_id=order_id,
        action="saga_refund_completed",
        actor="chaos_saga",
        details={"refund_id": refund_id, "idempotency_key": idempotency_key},
        commit=False,
    )
    db.commit()
    return {
        "status": "completed",
        "shipment_cancelled": shipment is not None and shipment.status == "cancelled",
        "refund_id": refund_id,
        "idempotency_key": idempotency_key,
        "duplicate": False,
    }


def recover_saga_refund(
    db: Session,
    *,
    order_id: str,
    idempotency_key: str,
    amount: Decimal,
    approval_id: str | None = None,
) -> dict[str, Any]:
    """Saga-style recovery inspecting refund_attempts/refunds by the SAME idempotency_key.

    - If completed -> return original result
    - If not completed (failed/timed_out) -> retry safely using the same key
    - If unknown (or pending) -> escalate and do NOT issue a new refund blindly
    """
    completed_refund = db.execute(
        select(Refund).where(
            Refund.idempotency_key == idempotency_key,
            Refund.status == "completed",
        )
    ).scalar_one_or_none()
    if completed_refund is not None:
        return {
            "action": "returned_original",
            "status": "completed",
            "refund_id": completed_refund.refund_id,
            "order_id": completed_refund.order_id,
            "amount": str(completed_refund.amount),
            "idempotency_key": idempotency_key,
        }

    attempt = db.execute(
        select(RefundAttempt).where(RefundAttempt.idempotency_key == idempotency_key)
    ).scalar_one_or_none()

    if attempt is None or attempt.status in ("unknown", "pending"):
        reason = (
            "no_persisted_attempt"
            if attempt is None
            else f"attempt_status_{attempt.status}"
        )
        record_audit_log(
            db,
            order_id=order_id,
            action="saga_recovery_escalated",
            actor="chaos_saga",
            details={"idempotency_key": idempotency_key, "reason": reason},
        )
        return {
            "action": "escalated",
            "status": "unknown",
            "order_id": order_id,
            "idempotency_key": idempotency_key,
            "reason": reason,
        }

    if attempt.status in ("completed", "succeeded"):
        return {
            "action": "returned_original",
            "status": "completed",
            "order_id": attempt.order_id,
            "idempotency_key": idempotency_key,
        }

    # Not completed (failed / timed_out) -> safe retry using the SAME idempotency_key.
    retry_result = execute_chaos_saga(
        db,
        order_id=order_id,
        idempotency_key=idempotency_key,
        amount=amount,
        approval_id=approval_id,
    )
    retry_result["action"] = "retried_safely"
    return retry_result
