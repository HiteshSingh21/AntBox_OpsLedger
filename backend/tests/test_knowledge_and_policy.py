"""Tests for policy engine, knowledge ingestion/retrieval/citations, and audit logging."""

from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db.seed import seed_database
from app.db.session import create_db_engine, init_db
from app.knowledge.citations import format_citation
from app.knowledge.ingestion import ingest_policy_documents
from app.knowledge.retrieval import LocalBowEmbedder, PolicyRetriever
from app.models import AuditLog
from app.services.audit_service import record_audit_log
from app.services.policy_engine import resolve_policy


def test_ingestion_parses_all_10_documents() -> None:
    chunks = ingest_policy_documents()
    doc_ids = {c.document_id for c in chunks}
    assert len(doc_ids) == 10
    assert {
        "refund_policy",
        "shipping_sla",
        "fraud_escalation",
        "warranty_policy",
        "regional_exceptions",
        "account_tiers",
        "cancellation_policy",
        "damaged_items",
        "payment_policy",
        "refund_addendum_2026",
    } == doc_ids

    for c in chunks:
        assert c.document_id
        assert c.section
        assert c.text
        assert c.effective_from
        assert c.category
        assert c.priority


def test_citation_formatting() -> None:
    assert format_citation("account_tiers", "4.1") == "[Account Tier Rules, Section 4.1]"
    assert format_citation("refund_policy", "Section 3.2: Restocking Fee") == "[Refund Policy, Section 3.2]"
    assert format_citation("refund_addendum_2026", "2.2") == "[Refund Policy Addendum (2026), Section 2.2]"


def test_retriever_returns_relevant_chunk_and_abstains() -> None:
    chunks = ingest_policy_documents()
    bow = LocalBowEmbedder()
    bow.fit([f"{c.document_id} {c.category} {c.text}" for c in chunks])
    retriever = PolicyRetriever(chunks=chunks, embedder=bow, confidence_threshold=0.25)

    res = retriever.retrieve("defective product restocking fee exempt addendum", top_k=3)
    assert not res.abstain
    assert res.results[0].document_id == "refund_addendum_2026"
    assert res.top_score >= 0.25

    off_topic = retriever.retrieve("quantum banana telescope recipe", top_k=3)
    assert off_topic.abstain is True
    assert off_topic.top_score < 0.25


def test_policy_engine_standard_vs_defective_override() -> None:
    # Standard non-defective within 14 days -> 10% restocking fee
    std_ok = resolve_policy(
        {"tier": "Standard", "is_defective": False, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 12, 15),
    )
    assert std_ok.eligible is True
    assert std_ok.winning_rule is not None
    assert std_ok.winning_rule.rule_id == "refund_policy_3_2"
    assert std_ok.restocking_fee_rate == Decimal("0.10")

    # Defective on 2026-12-15 -> addendum 2.2 overrides refund_policy 3.2 -> 0% fee
    defective_after = resolve_policy(
        {"tier": "Standard", "is_defective": True, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 12, 15),
    )
    assert defective_after.eligible is True
    assert defective_after.winning_rule is not None
    assert defective_after.winning_rule.rule_id == "refund_addendum_2026_2_2"
    assert defective_after.restocking_fee_rate == Decimal("0.00")
    assert "[Refund Policy Addendum (2026), Section 2.2]" in defective_after.citations

    # Defective before 2026-12-01 -> addendum not yet effective
    defective_before = resolve_policy(
        {"tier": "Standard", "is_defective": True, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 11, 30),
    )
    assert defective_before.winning_rule is None or defective_before.winning_rule.rule_id != "refund_addendum_2026_2_2"


def test_policy_engine_enterprise_and_fraud_hold() -> None:
    ent = resolve_policy(
        {"tier": "Enterprise", "is_defective": False, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 40},
        as_of_date=date(2026, 12, 15),
    )
    assert ent.eligible is True
    assert ent.winning_rule is not None
    assert ent.winning_rule.rule_id == "account_tiers_4_1"
    assert ent.restocking_fee_rate == Decimal("0.00")
    assert "[Account Tier Rules, Section 4.1]" in ent.citations

    fraud = resolve_policy(
        {"tier": "Enterprise", "is_defective": True, "fraud_flagged": True, "region": "us-east", "days_since_delivery": 2},
        as_of_date=date(2026, 12, 15),
    )
    assert fraud.eligible is False
    assert fraud.winning_rule is not None
    assert fraud.winning_rule.rule_id == "fraud_escalation_1_1"


def test_audit_service_writes_immutable_row() -> None:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db: Session = session_factory()
    try:
        seed_database(db)
        entry = record_audit_log(
            db,
            order_id="ORD-1001",
            action="policy_evaluated",
            actor="policy_engine",
            details={"rule_id": "refund_policy_3_2", "fee_rate": "0.10"},
        )
        fetched = db.get(AuditLog, entry.log_id)
        assert fetched is not None
        assert fetched.action == "policy_evaluated"
        assert fetched.actor == "policy_engine"
        assert fetched.details_json["rule_id"] == "refund_policy_3_2"
    finally:
        db.close()
        engine.dispose()
