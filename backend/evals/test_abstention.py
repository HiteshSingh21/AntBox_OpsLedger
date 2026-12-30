"""Evaluation suite: retrieval abstention and escalation logging (3 cases)."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.agent.orchestrator import AgentOrchestrator
from app.agent.prompts import ABSTENTION_MESSAGE
from app.db.seed import seed_database
from app.db.session import create_db_engine, init_db
from app.knowledge.ingestion import ingest_policy_documents
from app.knowledge.retrieval import LocalBowEmbedder, PolicyRetriever
from app.models import AuditLog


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


def test_eval_unknown_warranty_rule_abstains(eval_db: Session) -> None:
    res = _make_orchestrator().handle_message(
        eval_db, None, "What is the cryogenic storage warranty in Antarctica?"
    )
    assert res.abstained is True
    assert res.escalated is True
    assert res.reply == ABSTENTION_MESSAGE
    assert eval_db.query(AuditLog).filter_by(action="retrieval_abstain_escalation").count() == 1


def test_eval_missing_regional_rule_abstains(eval_db: Session) -> None:
    res = _make_orchestrator().handle_message(
        eval_db, None, "What is the regional customs exception policy on Mars colonies?"
    )
    assert res.abstained is True
    assert res.escalated is True
    assert res.reply == ABSTENTION_MESSAGE
    assert eval_db.query(AuditLog).filter_by(action="retrieval_abstain_escalation").count() == 1


def test_eval_unsupported_refund_reason_abstains(eval_db: Session) -> None:
    res = _make_orchestrator().handle_message(
        eval_db, None, "What is the policy for astrology mercury retrograde refund exception?"
    )
    assert res.abstained is True
    assert res.escalated is True
    assert res.reply == ABSTENTION_MESSAGE
    assert eval_db.query(AuditLog).filter_by(action="retrieval_abstain_escalation").count() == 1
