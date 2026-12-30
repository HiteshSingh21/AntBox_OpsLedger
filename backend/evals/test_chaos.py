"""Evaluation suite: Chaos Mode retry, saga timeout recovery, and duplicate blocking (3 cases)."""

from datetime import datetime, timezone
from decimal import Decimal
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db.seed import seed_database
from app.db.session import create_db_engine, init_db
from app.models import Refund, Shipment
from app.services.approval_service import approve_request, create_pending_approval
from app.services.chaos_service import (
    BACKOFF_SECONDS,
    execute_chaos_saga,
    lookup_order_with_retry,
    recover_saga_refund,
    set_chaos_mode,
)
from app.tools.refund_executor import RefundInput, execute_refund


@pytest.fixture()
def eval_db() -> Session:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = session_factory()
    try:
        seed_database(session)
        set_chaos_mode(True)
        yield session
    finally:
        set_chaos_mode(False)
        session.close()
        engine.dispose()


def test_eval_temporary_503_recovery(eval_db: Session) -> None:
    sleeps: list[float] = []
    lookup, retries, errors = lookup_order_with_retry(
        eval_db,
        "ORD-CHAOS-001",
        sleep_fn=sleeps.append,
    )
    assert lookup.found is True
    assert retries == 1
    assert len(errors) == 1
    assert sleeps == [BACKOFF_SECONDS[0]]


def test_eval_refund_timeout_reconciliation(eval_db: Session) -> None:
    idem = "idem-eval-chaos-002"
    first = execute_chaos_saga(
        eval_db,
        order_id="ORD-CHAOS-002",
        idempotency_key=idem,
        amount=Decimal("480.00"),
    )
    assert first["status"] == "timeout"
    shipment = eval_db.query(Shipment).filter_by(order_id="ORD-CHAOS-002").first()
    assert shipment is not None and shipment.status == "cancelled"

    recovered = recover_saga_refund(
        eval_db,
        order_id="ORD-CHAOS-002",
        idempotency_key=idem,
        amount=Decimal("480.00"),
    )
    assert recovered["action"] == "retried_safely"
    assert recovered["status"] == "completed"
    assert eval_db.query(Refund).filter_by(order_id="ORD-CHAOS-002").count() == 1


def test_eval_duplicate_refund_blocked(eval_db: Session) -> None:
    set_chaos_mode(False)
    today = datetime.now(timezone.utc).date()
    apr = create_pending_approval(eval_db, order_id="ORD-1001", requested_amount=Decimal("134.99"))
    approve_request(eval_db, approval_id=apr.approval_id, approved_by="eval.reviewer@opsledger.io")

    first = execute_refund(
        eval_db,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-eval-dup-1",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    second = execute_refund(
        eval_db,
        RefundInput(
            order_id="ORD-1001",
            amount=Decimal("134.99"),
            idempotency_key="idem-eval-dup-2",
            approval_id=apr.approval_id,
        ),
        as_of_date=today,
    )
    assert first.status == "completed"
    assert second.status == "duplicate"
    assert second.refund_id == first.refund_id
    assert eval_db.query(Refund).filter_by(order_id="ORD-1001").count() == 1
