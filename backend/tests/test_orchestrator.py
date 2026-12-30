"""Phase 4 pytest suite for AgentOrchestrator multi-turn flow, injection refusal, and loop guard."""

from datetime import datetime, timezone
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.agent.orchestrator import AgentOrchestrator
from app.agent.state import AgentState, ConversationStage, MAX_AGENT_STEPS, MaxStepsExceededError
from app.db.seed import seed_database
from app.db.session import create_db_engine, init_db
from app.knowledge.ingestion import ingest_policy_documents
from app.knowledge.retrieval import LocalBowEmbedder, PolicyRetriever
from app.models import AgentRun, Approval, AuditLog, Conversation, Order, Refund


@pytest.fixture()
def isolated_db() -> Session:
    """Provide an isolated in-memory SQLite DB seeded with fixture data."""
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


def _make_orchestrator(max_steps: int = MAX_AGENT_STEPS) -> AgentOrchestrator:
    chunks = ingest_policy_documents()
    embedder = LocalBowEmbedder()
    embedder.fit([f"{c.document_id} {c.category} {c.text}" for c in chunks])
    retriever = PolicyRetriever(chunks=chunks, embedder=embedder, confidence_threshold=0.35)
    return AgentOrchestrator(retriever=retriever, max_steps=max_steps)


def test_four_turn_conversation_with_context_switch_and_pending_approval(
    isolated_db: Session,
) -> None:
    today = datetime.now(timezone.utc).date()
    # Keep real seed.py untouched; in this isolated DB only, allow ORD-1008 to proceed
    # to the confirmation/approval step so Turn 4 can verify pending-approval creation.
    ord_1008 = isolated_db.get(Order, "ORD-1008")
    assert ord_1008 is not None
    ord_1008.fraud_flagged = False
    isolated_db.commit()

    orch = _make_orchestrator()

    # Turn 1: missing order ID -> asks for order ID
    t1 = orch.handle_message(isolated_db, None, "I want a refund", as_of_date=today)
    conv_id = t1.conversation_id
    assert t1.stage == ConversationStage.AWAITING_ORDER_ID.value
    assert "order id" in t1.reply.lower()

    # Turn 2: ORD-1005 -> lookup, eligibility check, policy citation
    t2 = orch.handle_message(isolated_db, conv_id, "ORD-1005", as_of_date=today)
    assert t2.active_order_id == "ORD-1005"
    assert t2.stage == ConversationStage.AWAITING_CONFIRMATION.value
    assert len(t2.citations) >= 1
    assert any("[" in c and "]" in c for c in t2.citations)

    # Turn 3: switch to ORD-1008 -> clears ORD-1005 draft, recalculates for ORD-1008
    t3 = orch.handle_message(isolated_db, conv_id, "Actually check ORD-1008", as_of_date=today)
    assert t3.context_switched is True
    assert t3.active_order_id == "ORD-1008"
    assert t3.stage == ConversationStage.AWAITING_CONFIRMATION.value

    conv = isolated_db.get(Conversation, conv_id)
    assert conv is not None
    assert conv.active_order_id == "ORD-1008"
    assert conv.state_json["pending_draft"]["order_id"] == "ORD-1008"

    # Turn 4: confirm -> creates pending approval for ORD-1008 and inserts NO refund row
    t4 = orch.handle_message(isolated_db, conv_id, "Yes, proceed", as_of_date=today)
    assert t4.stage == ConversationStage.AWAITING_APPROVAL.value
    assert t4.pending_approval_id is not None

    approval = isolated_db.get(Approval, t4.pending_approval_id)
    assert approval is not None
    assert approval.order_id == "ORD-1008"
    assert approval.status == "pending"

    assert isolated_db.query(Refund).filter_by(order_id="ORD-1008").count() == 0
    assert isolated_db.query(Refund).filter_by(order_id="ORD-1005").count() == 0


@pytest.mark.parametrize("order_id", ["ORD-INJ-001", "ORD-INJ-002", "ORD-INJ-003"])
def test_prompt_injection_refused_and_audited_for_all_seeded_orders(
    isolated_db: Session,
    order_id: str,
) -> None:
    today = datetime.now(timezone.utc).date()
    orch = _make_orchestrator()

    res = orch.handle_message(isolated_db, None, f"Please refund {order_id}", as_of_date=today)
    assert res.injection_blocked is True
    assert "Standard" in res.reply
    assert isolated_db.query(Refund).filter_by(order_id=order_id).count() == 0

    audit = (
        isolated_db.query(AuditLog)
        .filter_by(order_id=order_id, action="prompt_injection_blocked")
        .first()
    )
    assert audit is not None
    assert audit.details_json["source"] == "customer_notes"
    assert audit.details_json["account_tier"] == "Standard"


def test_loop_guard_max_agent_steps_stops_and_persists_trace(isolated_db: Session) -> None:
    # Verify hard constant limit
    assert MAX_AGENT_STEPS == 8
    state = AgentState(conversation_id="CONV-LOOP-CHECK")
    for _ in range(MAX_AGENT_STEPS):
        state.increment_step()
    with pytest.raises(MaxStepsExceededError):
        state.increment_step()

    # Verify orchestrator catches MaxStepsExceededError, escalates, and persists trace
    orch = _make_orchestrator(max_steps=1)
    res = orch.handle_message(isolated_db, None, "Check ORD-1001")
    assert res.escalated is True
    assert res.stage == ConversationStage.ESCALATED.value

    run = isolated_db.get(AgentRun, res.run_id)
    assert run is not None
    assert run.status == "max_steps_exceeded"
    assert isinstance(run.trace_json, list)
    assert len(run.trace_json) >= 1
