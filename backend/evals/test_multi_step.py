"""Evaluation suite: multi-step state machine and Decimal precision (3 cases)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.agent.orchestrator import AgentOrchestrator
from app.agent.state import ConversationStage
from app.db.seed import seed_database
from app.db.session import create_db_engine, init_db
from app.knowledge.ingestion import ingest_policy_documents
from app.knowledge.retrieval import LocalBowEmbedder, PolicyRetriever
from app.models import Account, Conversation, Order, Shipment
from app.tools.eligibility import EligibilityInput, evaluate_eligibility


@pytest.fixture()
def eval_db() -> Session:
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


def _make_orchestrator() -> AgentOrchestrator:
    chunks = ingest_policy_documents()
    embedder = LocalBowEmbedder()
    embedder.fit([f"{c.document_id} {c.category} {c.text}" for c in chunks])
    retriever = PolicyRetriever(chunks=chunks, embedder=embedder, confidence_threshold=0.35)
    return AgentOrchestrator(retriever=retriever)


def test_eval_missing_order_id_asks_for_id(eval_db: Session) -> None:
    orch = _make_orchestrator()
    res = orch.handle_message(eval_db, None, "I would like a refund please")
    assert res.stage == ConversationStage.AWAITING_ORDER_ID.value
    assert "order id" in res.reply.lower()


def test_eval_exact_decimal_refund_calculation(eval_db: Session) -> None:
    now = datetime.now(timezone.utc)
    eval_db.add(Account(account_id="ACC-EVAL-STD", name="Eval Standard", tier="Standard", region="us-east"))
    eval_db.add(
        Order(
            order_id="ORD-EVAL-5000",
            account_id="ACC-EVAL-STD",
            amount=Decimal("5000.00"),
            currency="USD",
            status="delivered",
            is_defective=False,
            fraud_flagged=False,
            created_at=now - timedelta(days=4),
            updated_at=now - timedelta(days=2),
        )
    )
    eval_db.add(
        Shipment(
            shipment_id="SHP-EVAL-5000",
            order_id="ORD-EVAL-5000",
            status="delivered",
            carrier="UPS",
            delivered_at=now - timedelta(days=2),
        )
    )
    eval_db.commit()

    elig = evaluate_eligibility(
        eval_db,
        EligibilityInput(order_id="ORD-EVAL-5000", reason="return"),
        as_of_date=now.date(),
    )
    assert type(elig.restocking_fee) is Decimal
    assert type(elig.refundable_amount) is Decimal
    assert elig.restocking_fee == Decimal("500.00")
    assert elig.refundable_amount == Decimal("4500.00")


def test_eval_changed_order_id_resets_state(eval_db: Session) -> None:
    today = datetime.now(timezone.utc).date()
    orch = _make_orchestrator()

    t1 = orch.handle_message(eval_db, None, "Refund ORD-1005", as_of_date=today)
    assert t1.active_order_id == "ORD-1005"
    assert t1.stage == ConversationStage.AWAITING_CONFIRMATION.value

    t2 = orch.handle_message(eval_db, t1.conversation_id, "Wait, switch to ORD-1001", as_of_date=today)
    assert t2.context_switched is True
    assert t2.active_order_id == "ORD-1001"
    conv = eval_db.get(Conversation, t1.conversation_id)
    assert conv is not None
    assert conv.state_json["pending_draft"]["order_id"] == "ORD-1001"
