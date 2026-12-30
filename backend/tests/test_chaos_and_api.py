"""Tests for Chaos Mode failure simulation, saga recovery, and FastAPI REST endpoints."""

from decimal import Decimal
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.seed import seed_database
from app.db.session import create_db_engine, get_db, init_db
from app.main import app
from app.models import Refund, RefundAttempt, Shipment
from app.services.chaos_service import (
    BACKOFF_SECONDS,
    MAX_RETRIES,
    execute_chaos_saga,
    is_chaos_enabled,
    lookup_order_with_retry,
    recover_saga_refund,
    set_chaos_mode,
)


@pytest.fixture()
def isolated_db() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = session_factory()
    try:
        seed_database(session)
        set_chaos_mode(False)
        yield session
    finally:
        set_chaos_mode(False)
        session.close()
        engine.dispose()


@pytest.fixture()
def client(isolated_db: Session) -> TestClient:
    def _override_get_db():
        yield isolated_db

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_chaos_001_retries_503_and_succeeds_on_attempt_2(isolated_db: Session) -> None:
    set_chaos_mode(True)
    sleeps: list[float] = []

    lookup, retries, errors = lookup_order_with_retry(
        isolated_db,
        "ORD-CHAOS-001",
        sleep_fn=sleeps.append,
    )

    assert lookup.found is True
    assert retries == 1
    assert len(errors) == 1
    assert "503" in errors[0]
    assert sleeps == [BACKOFF_SECONDS[0]]


def test_chaos_002_saga_timeout_and_recovery_paths(isolated_db: Session) -> None:
    set_chaos_mode(True)
    idem = "idem-chaos-002-saga"

    # Attempt 1: shipment cancelled, refund times out
    first = execute_chaos_saga(
        isolated_db,
        order_id="ORD-CHAOS-002",
        idempotency_key=idem,
        amount=Decimal("480.00"),
    )
    assert first["status"] == "timeout"
    assert first["shipment_cancelled"] is True
    shipment = isolated_db.query(Shipment).filter_by(order_id="ORD-CHAOS-002").first()
    assert shipment is not None and shipment.status == "cancelled"

    attempt = isolated_db.query(RefundAttempt).filter_by(idempotency_key=idem).first()
    assert attempt is not None and attempt.status == "failed"
    assert isolated_db.query(Refund).filter_by(order_id="ORD-CHAOS-002").count() == 0

    # Recovery 1 (failed -> retried safely with SAME idempotency key -> completes)
    rec1 = recover_saga_refund(
        isolated_db,
        order_id="ORD-CHAOS-002",
        idempotency_key=idem,
        amount=Decimal("480.00"),
    )
    assert rec1["action"] == "retried_safely"
    assert rec1["status"] == "completed"
    assert isolated_db.query(Refund).filter_by(order_id="ORD-CHAOS-002").count() == 1

    # Recovery 2 (completed -> returns original result without duplicate)
    rec2 = recover_saga_refund(
        isolated_db,
        order_id="ORD-CHAOS-002",
        idempotency_key=idem,
        amount=Decimal("480.00"),
    )
    assert rec2["action"] == "returned_original"
    assert rec2["refund_id"] == rec1["refund_id"]

    # Recovery 3 (unknown/no attempt -> escalates, does NOT create refund)
    rec3 = recover_saga_refund(
        isolated_db,
        order_id="ORD-CHAOS-002",
        idempotency_key="idem-unknown-key",
        amount=Decimal("480.00"),
    )
    assert rec3["action"] == "escalated"
    assert isolated_db.query(Refund).filter_by(order_id="ORD-CHAOS-002").count() == 1


def test_api_endpoints_end_to_end(client: TestClient) -> None:
    # /health
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # /api/chaos/toggle
    tog_on = client.post("/api/chaos/toggle", json={"enabled": True})
    assert tog_on.status_code == 200
    assert tog_on.json()["enabled"] is True
    assert tog_on.json()["max_retries"] == MAX_RETRIES
    assert is_chaos_enabled() is True

    tog_off = client.post("/api/chaos/toggle", json={"enabled": False})
    assert tog_off.status_code == 200
    assert tog_off.json()["enabled"] is False

    # /api/orders & /api/orders/{id}
    orders = client.get("/api/orders")
    assert orders.status_code == 200
    assert len(orders.json()) >= 25

    ord_1001 = client.get("/api/orders/ORD-1001")
    assert ord_1001.status_code == 200
    assert ord_1001.json()["found"] is True

    # /api/eligibility
    elig = client.post("/api/eligibility", json={"order_id": "ORD-1001", "reason": "return"})
    assert elig.status_code == 200
    assert elig.json()["eligible"] is True

    # /api/approvals create, approve, reject
    apr = client.post(
        "/api/approvals",
        json={"order_id": "ORD-1001", "requested_amount": "134.99"},
    )
    assert apr.status_code == 200
    apr_id = apr.json()["approval_id"]

    approved = client.post(
        f"/api/approvals/{apr_id}/approve",
        json={"approved_by": "ops.lead@opsledger.io", "verified": True},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    apr2 = client.post(
        "/api/approvals",
        json={"order_id": "ORD-2001", "requested_amount": "513.00"},
    )
    apr2_id = apr2.json()["approval_id"]
    rejected = client.post(
        f"/api/approvals/{apr2_id}/reject",
        json={"rejected_by": "ops.lead@opsledger.io", "reason": "policy check"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    # /api/chat & /api/traces/{id}
    chat = client.post("/api/chat", json={"message": "Check ORD-1001"})
    assert chat.status_code == 200
    run_id = chat.json()["run_id"]

    trace = client.get(f"/api/traces/{run_id}")
    assert trace.status_code == 200
    assert trace.json()["run_id"] == run_id
    assert len(trace.json()["trace"]) >= 1

    # /api/refunds
    refunds = client.get("/api/refunds")
    assert refunds.status_code == 200
    assert isinstance(refunds.json(), list)
