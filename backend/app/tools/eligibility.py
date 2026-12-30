"""Refund eligibility evaluation tool using Decimal arithmetic exclusively."""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.knowledge.citations import format_citation
from app.models import Account, Order, Refund, Shipment
from app.services.policy_engine import resolve_policy

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")
APPROVAL_THRESHOLD = Decimal("500.00")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class EligibilityInput(BaseModel):
    """Input schema for deterministic refund eligibility check."""

    order_id: str
    reason: str


class EligibilityOutput(BaseModel):
    """Output schema for refund eligibility evaluation."""

    eligible: bool
    refundable_amount: Decimal
    restocking_fee: Decimal
    reason: str
    policy_references: list[str] = Field(default_factory=list)
    requires_approval: bool = False


def evaluate_eligibility(
    db: Session,
    payload: EligibilityInput,
    as_of_date: date | None = None,
) -> EligibilityOutput:
    """Evaluate refund eligibility using strict Decimal math and policy_engine."""
    order = db.get(Order, payload.order_id)
    if order is None:
        return EligibilityOutput(
            eligible=False,
            refundable_amount=ZERO,
            restocking_fee=ZERO,
            reason=f"Order '{payload.order_id}' not found.",
            policy_references=[],
            requires_approval=False,
        )

    account = db.get(Account, order.account_id)
    tier = account.tier if account is not None else "Standard"
    region = account.region if account is not None else "unknown"

    completed_refund = db.execute(
        select(Refund).where(
            Refund.order_id == order.order_id,
            Refund.status == "completed",
        )
    ).scalar_one_or_none()
    if completed_refund is not None:
        return EligibilityOutput(
            eligible=False,
            refundable_amount=ZERO,
            restocking_fee=ZERO,
            reason=f"Order '{order.order_id}' already has a completed refund ({completed_refund.refund_id}).",
            policy_references=[format_citation("payment_policy", "1.1")],
            requires_approval=False,
        )

    shipment = db.execute(
        select(Shipment)
        .where(Shipment.order_id == order.order_id)
        .limit(1)
    ).scalar_one_or_none()

    effective_date = as_of_date or datetime.now(timezone.utc).date()
    days_since_delivery: int | None = None
    if shipment is not None and shipment.delivered_at is not None:
        delivered_date = shipment.delivered_at.date()
        days_since_delivery = max((effective_date - delivered_date).days, 0)

    context = {
        "order_id": order.order_id,
        "tier": tier,
        "region": region,
        "is_defective": order.is_defective,
        "fraud_flagged": order.fraud_flagged,
        "days_since_delivery": days_since_delivery,
        "reason": payload.reason,
    }

    decision = resolve_policy(context, as_of_date=effective_date)

    if not decision.eligible:
        denial_reason = (
            "Order is flagged for fraud and placed on hold."
            if order.fraud_flagged
            else "Order does not meet refund eligibility criteria."
        )
        return EligibilityOutput(
            eligible=False,
            refundable_amount=ZERO,
            restocking_fee=ZERO,
            reason=denial_reason,
            policy_references=decision.citations,
            requires_approval=False,
        )

    order_amount = _quantize(Decimal(order.amount))
    fee_rate = Decimal(decision.restocking_fee_rate)
    restocking_fee = _quantize(order_amount * fee_rate)
    refundable_amount = _quantize(order_amount - restocking_fee)
    requires_approval = refundable_amount > APPROVAL_THRESHOLD

    refs = list(decision.citations)
    approval_ref = format_citation("refund_policy", "4.1")
    if requires_approval and approval_ref not in refs:
        refs.append(approval_ref)

    return EligibilityOutput(
        eligible=True,
        refundable_amount=refundable_amount,
        restocking_fee=restocking_fee,
        reason=(
            f"Eligible for refund of {refundable_amount} {order.currency} "
            f"(restocking fee: {restocking_fee} {order.currency})."
        ),
        policy_references=refs,
        requires_approval=requires_approval,
    )
