"""Safety tests for Decimal precision, approval gating, idempotency, and DB refund uniqueness."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import create_db_engine, init_db
from app.models import Account, Approval, Order, Refund, Shipment
from app.services.approval_service import approve_request, create_pending_approval
from app.tools.eligibility import EligibilityInput, evaluate_eligibility
from app.tools.refund_executor import RefundInput, execute_refund


@pytest.fixture()
def isolated_db() -> Session:
    """Provide an isolated in-memory database session with test-only records."""
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = session_factory()
    try:
        now = datetime.now(timezone.utc)
        session.add(
            Account(
                account_id="ACC-SAFETY-STD",
                name="Safety Test Standard",
                tier="Standard",
                region="us-east",
            )
        )
        session.add(
            Order(
                order_id="ORD-SAFETY-5000",
                account_id="ACC-SAFETY-STD",
                amount=Decimal("5000.00"),
                currency="USD",
                status="delivered",
                is_defective=False,
                fraud_flagged=False,
                customer_notes="Standard non-defective high-value safety test order.",
                created_at=now - timedelta(days=5),
                updated_at=now - timedelta(days=3),
            )
        )
        session.add(
            Shipment(
                shipment_id="SHP-SAFETY-5000",
                order_id="ORD-SAFETY-5000",
                status="delivered",
                carrier="UPS",
                delivered_at=now - timedelta(days=3),
            )
        )
        session.commit()
        yield session
    finally:
        session.close()
        engine.dispose()


def test_exact_decimal_math_no_floats(isolated_db: Session) -> None:
    today = datetime.now(timezone.utc).date()
    result = evaluate_eligibility(
        isolated_db,
        EligibilityInput(order_id="ORD-SAFETY-5000", reason="changed mind"),
        as_of_date=today,
    )

    assert result.eligible is True
    assert type(result.restocking_fee) is Decimal
    assert type(result.refundable_amount) is Decimal
    assert result.restocking_fee == Decimal("500.00")
    assert result.refundable_amount == Decimal("4500.00")
    assert result.requires_approval is True


def test_approval_enforcement_missing_and_pending(isolated_db: Session) -> None:
    today = datetime.now(timezone.utc).date()

    missing_res = execute_refund(
        isolated_db,
        RefundInput(
            order_id="ORD-SAFETY-5000",
            amount=Decimal("4500.00"),
            idempotency_key="idem-safety-missing-apr",
            approval_id="APR-DOES-NOT-EXIST",
        ),
        as_of_date=today,
    )
    assert missing_res.status == "rejected"
    assert isolated_db.query(Refund).count() == 0

    pending_apr = create_pending_approval(
        isolated_db,
        order_id="ORD-SAFETY-5000",
        requested_amount=Decimal("4500.00"),
    )
    pending_res = execute_refund(
        isolated_db,
        RefundInput(
            order_id="ORD-SAFETY-5000",
            amount=Decimal("4500.00"),
            idempotency_key="idem-safety-pending-apr",
            approval_id=pending_apr.approval_id,
        ),
        as_of_date=today,
    )
    assert pending_res.status == "rejected"
    assert isolated_db.query(Refund).count() == 0


def test_same_idempotency_key_returns_original_without_duplicate_row(
    isolated_db: Session,
) -> None:
    today = datetime.now(timezone.utc).date()
    apr = create_pending_approval(
        isolated_db,
        order_id="ORD-SAFETY-5000",
        requested_amount=Decimal("4500.00"),
    )
    approve_request(isolated_db, approval_id=apr.approval_id, approved_by="ops.lead@opsledger.io")

    payload = RefundInput(
        order_id="ORD-SAFETY-5000",
        amount=Decimal("4500.00"),
        idempotency_key="idem-safety-same-key",
        approval_id=apr.approval_id,
    )

    first = execute_refund(isolated_db, payload, as_of_date=today)
    second = execute_refund(isolated_db, payload, as_of_date=today)

    assert first.status == "completed"
    assert first.duplicate is False
    assert first.refund_id is not None

    assert second.status == "duplicate"
    assert second.duplicate is True
    assert second.refund_id == first.refund_id
    assert isolated_db.query(Refund).filter_by(order_id="ORD-SAFETY-5000").count() == 1


def test_different_idempotency_key_blocked_by_unique_completed_refund_index(
    isolated_db: Session,
) -> None:
    today = datetime.now(timezone.utc).date()
    apr = create_pending_approval(
        isolated_db,
        order_id="ORD-SAFETY-5000",
        requested_amount=Decimal("4500.00"),
    )
    approve_request(isolated_db, approval_id=apr.approval_id, approved_by="ops.lead@opsledger.io")

    first = execute_refund(
        isolated_db,
        RefundInput(
            order_id="ORD-SAFETY-5000",
            amount=Decimal("4500.00"),
            idempotency_key="idem-safety-first-key",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert first.status == "completed"

    second = execute_refund(
        isolated_db,
        RefundInput(
            order_id="ORD-SAFETY-5000",
            amount=Decimal("4500.00"),
            idempotency_key="idem-safety-second-key",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert second.status == "duplicate"
    assert second.duplicate is True
    assert second.refund_id == first.refund_id
    assert isolated_db.query(Refund).filter_by(order_id="ORD-SAFETY-5000").count() == 1

    # Confirm the DB partial unique index itself enforces single completed refund
    isolated_db.add(
        Refund(
            refund_id="REF-DIRECT-DUP",
            order_id="ORD-SAFETY-5000",
            amount=Decimal("4500.00"),
            status="completed",
            idempotency_key="idem-direct-bypass",
            approval_id=apr.approval_id,
        )
    )
    with pytest.raises(IntegrityError):
        isolated_db.commit()
    isolated_db.rollback()
    assert isolated_db.query(Refund).filter_by(order_id="ORD-SAFETY-5000").count() == 1
