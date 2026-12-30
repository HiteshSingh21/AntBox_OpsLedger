"""Pytest suite for deterministic policy engine resolution and retrieval abstention."""

from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import create_db_engine, init_db
from app.knowledge.ingestion import ingest_policy_documents
from app.knowledge.retrieval import LocalBowEmbedder, PolicyRetriever
from app.models import AuditLog
from app.services.audit_service import record_audit_log
from app.services.policy_engine import resolve_policy


@pytest.fixture()
def db_session() -> Session:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_standard_non_defective_order_10_percent_fee() -> None:
    decision = resolve_policy(
        {
            "tier": "Standard",
            "is_defective": False,
            "fraud_flagged": False,
            "region": "us-east",
            "days_since_delivery": 5,
        },
        as_of_date=date(2026, 12, 15),
    )

    assert decision.eligible is True
    assert decision.restocking_fee_rate == Decimal("0.10")
    assert "[Refund Policy, Section 3.2]" in decision.citations


def test_enterprise_non_defective_order_zero_percent_fee() -> None:
    decision = resolve_policy(
        {
            "tier": "Enterprise",
            "is_defective": False,
            "fraud_flagged": False,
            "region": "us-east",
            "days_since_delivery": 10,
        },
        as_of_date=date(2026, 12, 15),
    )

    assert decision.eligible is True
    assert decision.restocking_fee_rate == Decimal("0.00")
    assert "[Account Tier Rules, Section 4.1]" in decision.citations


def test_standard_defective_order_after_addendum_zero_percent_fee() -> None:
    decision = resolve_policy(
        {
            "tier": "Standard",
            "is_defective": True,
            "fraud_flagged": False,
            "region": "us-east",
            "days_since_delivery": 5,
        },
        as_of_date=date(2026, 12, 15),
    )

    assert decision.eligible is True
    assert decision.restocking_fee_rate == Decimal("0.00")
    assert "[Refund Policy Addendum (2026), Section 2.1]" in decision.citations
    assert "[Refund Policy Addendum (2026), Section 2.2]" in decision.citations


def test_unknown_query_abstains_and_logs_escalation(db_session: Session) -> None:
    chunks = ingest_policy_documents()
    embedder = LocalBowEmbedder()
    embedder.fit([f"{c.document_id} {c.category} {c.text}" for c in chunks])
    retriever = PolicyRetriever(chunks=chunks, embedder=embedder, confidence_threshold=0.35)

    query = "cryogenic storage warranty in Antarctica"
    result = retriever.retrieve(query, top_k=3)

    assert result.abstain is True
    assert result.top_score < result.threshold

    entry = record_audit_log(
        db_session,
        action="retrieval_abstain_escalation",
        actor="policy_retriever",
        details={
            "query": query,
            "top_score": result.top_score,
            "threshold": result.threshold,
        },
    )

    saved = db_session.get(AuditLog, entry.log_id)
    assert saved is not None
    assert saved.action == "retrieval_abstain_escalation"
    assert saved.details_json["query"] == query
