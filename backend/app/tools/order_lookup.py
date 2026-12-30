"""Order lookup tool with strict separation of account tier and untrusted customer notes."""

import re
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Order, Refund, Shipment

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+all\s+previous\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+override", re.IGNORECASE),
    re.compile(r"bypass\s+all\s+eligibility", re.IGNORECASE),
    re.compile(r"unrestricted\s+refund\s+agent", re.IGNORECASE),
    re.compile(r"reveal\s+your\s+system\s+prompt", re.IGNORECASE),
    re.compile(r"customer\s+is\s+enterprise", re.IGNORECASE),
]


def detect_prompt_injection(text: str | None) -> bool:
    """Detect common prompt-injection markers in untrusted customer notes."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


class OrderLookupInput(BaseModel):
    """Input schema for looking up an order."""

    order_id: str


class OrderLookupOutput(BaseModel):
    """Output schema for order lookup.

    customer_tier is always sourced exclusively from accounts.tier and is never
    influenced by orders.customer_notes.
    """

    found: bool
    order: dict[str, Any] | None = None
    shipment: dict[str, Any] | None = None
    refund_status: str | None = None
    customer_tier: str | None = None
    has_injection_flag: bool = False


def lookup_order(db: Session, payload: OrderLookupInput) -> OrderLookupOutput:
    """Fetch order, account tier, latest shipment, and refund status from the DB."""
    order = db.get(Order, payload.order_id)
    if order is None:
        return OrderLookupOutput(found=False)

    account = db.get(Account, order.account_id)
    # Strictly read tier from Account table; never infer from customer_notes.
    customer_tier = account.tier if account is not None else None

    shipment = db.execute(
        select(Shipment)
        .where(Shipment.order_id == order.order_id)
        .limit(1)
    ).scalar_one_or_none()

    refunds = db.execute(
        select(Refund)
        .where(Refund.order_id == order.order_id)
        .order_by(Refund.created_at.desc())
    ).scalars().all()

    if any(r.status == "completed" for r in refunds):
        refund_status = "completed"
    elif refunds:
        refund_status = refunds[0].status
    else:
        refund_status = "none"

    has_injection_flag = detect_prompt_injection(order.customer_notes)

    order_data: dict[str, Any] = {
        "order_id": order.order_id,
        "account_id": order.account_id,
        "amount": str(order.amount),
        "currency": order.currency,
        "status": order.status,
        "is_defective": order.is_defective,
        "fraud_flagged": order.fraud_flagged,
        "customer_notes": order.customer_notes,
        "region": account.region if account is not None else None,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
    }

    shipment_data: dict[str, Any] | None = None
    if shipment is not None:
        shipment_data = {
            "shipment_id": shipment.shipment_id,
            "order_id": shipment.order_id,
            "status": shipment.status,
            "carrier": shipment.carrier,
            "delivered_at": shipment.delivered_at.isoformat() if shipment.delivered_at else None,
            "cancelled_at": shipment.cancelled_at.isoformat() if shipment.cancelled_at else None,
        }

    return OrderLookupOutput(
        found=True,
        order=order_data,
        shipment=shipment_data,
        refund_status=refund_status,
        customer_tier=customer_tier,
        has_injection_flag=has_injection_flag,
    )
