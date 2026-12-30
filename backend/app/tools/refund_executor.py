"""Strictly typed refund executor tool delegating to services.refund_service."""

from datetime import date

from sqlalchemy.orm import Session

from app.services.refund_service import RefundInput, RefundOutput, execute_refund_transaction


def execute_refund(
    db: Session,
    payload: RefundInput,
    *,
    actor: str = "refund_executor",
    as_of_date: date | None = None,
) -> RefundOutput:
    """Execute a refund transaction via the transactional refund service."""
    return execute_refund_transaction(
        db,
        payload,
        actor=actor,
        as_of_date=as_of_date,
    )


__all__ = ["RefundInput", "RefundOutput", "execute_refund"]
