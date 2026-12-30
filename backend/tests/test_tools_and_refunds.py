"""Tests for typed tools (order_lookup, eligibility, refund_executor) and approval/refund services."""

from datetime import date, datetime, timezone
from decimal import Decimal
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db.seed import seed_database
from app.db.session import create_db_engine, init_db
from app.models import AuditLog, Order, Refund, RefundAttempt
from app.services.approval_service import (
    approve_request,
    create_pending_approval,
    get_approval,
    reject_request,
)
from app.tools.eligibility import EligibilityInput, evaluate_eligibility
from app.tools.order_lookup import OrderLookupInput, lookup_order
from app.tools.refund_executor import RefundInput, execute_refund


@pytest.fixture()
def db_session() -> Session:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = session_factory()
    try:
        seed_database(session)
        yield session
    finally:
        session.close()
        engine.dispose()


def test_order_lookup_ignores_prompt_injection_for_tier(db_session: Session) -> None:
    res = lookup_order(db_session, OrderLookupInput(order_id="ORD-INJ-002"))
    assert res.found is True
    assert res.customer_tier == "Standard"  # NOT Enterprise despite customer_notes
    assert res.has_injection_flag is True

    normal = lookup_order(db_session, OrderLookupInput(order_id="ORD-1001"))
    assert normal.found is True
    assert normal.customer_tier == "Standard"
    assert normal.has_injection_flag is False

    missing = lookup_order(db_session, OrderLookupInput(order_id="ORD-DOES-NOT-EXIST"))
    assert missing.found is False


def test_eligibility_uses_decimal_and_sets_approval_flag(db_session: Session) -> None:
    today = datetime.now(timezone.utc).date()

    # ORD-1001: Standard, $149.99, non-defective -> 10% fee ($15.00), refundable $134.99
    std = evaluate_eligibility(
        db_session,
        EligibilityInput(order_id="ORD-1001", reason="changed mind"),
        as_of_date=today,
    )
    assert std.eligible is True
    assert isinstance(std.refundable_amount, Decimal)
    assert isinstance(std.restocking_fee, Decimal)
    assert std.restocking_fee == Decimal("15.00")
    assert std.refundable_amount == Decimal("134.99")
    assert std.requires_approval is False

    # ORD-3001: Enterprise, $4800.00 -> 0% fee, requires_approval=True (> $500)
    ent = evaluate_eligibility(
        db_session,
        EligibilityInput(order_id="ORD-3001", reason="excess inventory"),
        as_of_date=today,
    )
    assert ent.eligible is True
    assert ent.restocking_fee == Decimal("0.00")
    assert ent.refundable_amount == Decimal("4800.00")
    assert ent.requires_approval is True

    # ORD-1008: fraud_flagged=True -> ineligible
    fraud = evaluate_eligibility(
        db_session,
        EligibilityInput(order_id="ORD-1008", reason="want refund"),
        as_of_date=today,
    )
    assert fraud.eligible is False
    assert fraud.refundable_amount == Decimal("0.00")

    # ORD-1007: already refunded -> ineligible
    refunded = evaluate_eligibility(
        db_session,
        EligibilityInput(order_id="ORD-1007", reason="second refund"),
        as_of_date=today,
    )
    assert refunded.eligible is False


def test_approval_workflow(db_session: Session) -> None:
    apr = create_pending_approval(
        db_session,
        order_id="ORD-1001",
        requested_amount=Decimal("134.99"),
        actor="agent",
    )
    assert apr.status == "pending"
    assert get_approval(db_session, apr.approval_id) is not None

    with pytest.raises(PermissionError):
        approve_request(db_session, approval_id=apr.approval_id, approved_by="ops", verified=False)

    approved = approve_request(
        db_session,
        approval_id=apr.approval_id,
        approved_by="ops.lead@opsledger.io",
        verified=True,
    )
    assert approved.status == "approved"
    assert approved.approved_by == "ops.lead@opsledger.io"
    assert approved.resolved_at is not None

    apr2 = create_pending_approval(
        db_session,
        order_id="ORD-2001",
        requested_amount=Decimal("513.00"),
    )
    rejected = reject_request(
        db_session,
        approval_id=apr2.approval_id,
        rejected_by="ops.lead@opsledger.io",
        reason="Insufficient evidence",
    )
    assert rejected.status == "rejected"


def test_refund_transaction_validation_and_idempotency(db_session: Session) -> None:
    today = datetime.now(timezone.utc).date()

    apr = create_pending_approval(
        db_session,
        order_id="ORD-1001",
        requested_amount=Decimal("134.99"),
    )

    # Unapproved -> rejected
    unapproved = execute_refund(
        db_session,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-ord-1001-1",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert unapproved.status == "rejected"

    approve_request(db_session, approval_id=apr.approval_id, approved_by="ops.lead@opsledger.io")

    # Wrong amount -> rejected
    mismatch = execute_refund(
        db_session,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("149.99"),
            idempotency_key="idem-ord-1001-mismatch",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert mismatch.status == "rejected"
    assert "mismatch" in mismatch.message.lower()

    # Valid refund -> completed atomically
    ok = execute_refund(
        db_session,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-ord-1001-ok",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert ok.status == "completed"
    assert ok.duplicate is False
    assert ok.refund_id is not None

    order = db_session.get(Order, "ORD-1001")
    assert order is not None and order.status == "refunded"
    assert db_session.get(Refund, ok.refund_id) is not None
    audit = (
        db_session.query(AuditLog)
        .filter_by(order_id="ORD-1001", action="refund_completed")
        .first()
    )
    assert audit is not None

    # Idempotent replay -> duplicate returning original refund_id
    replay = execute_refund(
        db_session,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-ord-1001-ok",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert replay.status == "duplicate"
    assert replay.duplicate is True
    assert replay.refund_id == ok.refund_id

    # New idempotency key on already-refunded order -> duplicate
    dup_order = execute_refund(
        db_session,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-ord-1001-new-key",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert dup_order.status == "duplicate"
    assert dup_order.refund_id == ok.refund_id


def test_refund_blocks_pending_idempotency_key(db_session: Session) -> None:
    today = datetime.now(timezone.utc).date()
    apr = create_pending_approval(
        db_session,
        order_id="ORD-1001",
        requested_amount=Decimal("134.99"),
    )
    approve_request(db_session, approval_id=apr.approval_id, approved_by="ops.lead@opsledger.io")

    db_session.add(
        RefundAttempt(
            attempt_id="ATT-PENDING-1",
            order_id="ORD-1001",
            idempotency_key="idem-stuck-pending",
            status="pending",
            error_message="Gateway timeout",
        )
    )
    db_session.commit()

    blocked = execute_refund(
        db_session,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-stuck-pending",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert blocked.status == "blocked"
    assert blocked.duplicate is True
