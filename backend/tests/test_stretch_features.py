"""Tests for Phase 8 stretch features: grounding verification and BM25 + RRF hybrid retrieval."""

from decimal import Decimal

from app.knowledge.grounding import verify_grounding
from app.knowledge.ingestion import ingest_policy_documents
from app.knowledge.retrieval import LocalBowEmbedder, PolicyRetriever


def test_grounding_passes_valid_draft() -> None:
    draft = (
        "Order ORD-5000 is eligible for a refund of ₹4,500.00 "
        "(restocking fee: ₹500.00) per [Refund Policy, Section 3.2]."
    )
    result = verify_grounding(
        draft,
        allowed_amounts=[Decimal("4500.00"), Decimal("500.00")],
        allowed_citations=["[Refund Policy, Section 3.2]"],
    )
    assert result.grounded is True
    assert result.ungrounded_amounts == []
    assert result.ungrounded_citations == []
    assert "4500.00" in result.verified_amounts
    assert "500.00" in result.verified_amounts


def test_grounding_blocks_wrong_monetary_amount() -> None:
    draft = (
        "Order ORD-5000 is eligible for a refund of ₹5,000.00 "
        "per [Refund Policy, Section 3.2]."
    )
    result = verify_grounding(
        draft,
        allowed_amounts=[Decimal("4500.00"), Decimal("500.00")],
        allowed_citations=["[Refund Policy, Section 3.2]"],
    )
    assert result.grounded is False
    assert "5000.00" in result.ungrounded_amounts
    assert result.reason is not None


def test_grounding_blocks_unsupported_citation() -> None:
    draft = (
        "Order ORD-5000 is eligible for ₹4,500.00 "
        "per [Account Tier Rules, Section 4.1]."
    )
    result = verify_grounding(
        draft,
        allowed_amounts=[Decimal("4500.00")],
        allowed_citations=["[Refund Policy, Section 3.2]"],
    )
    assert result.grounded is False
    assert "[Account Tier Rules, Section 4.1]" in result.ungrounded_citations


def test_hybrid_rrf_retrieval_exact_and_semantic_and_abstention() -> None:
    chunks = ingest_policy_documents()
    embedder = LocalBowEmbedder()
    embedder.fit([f"{c.document_id} {c.category} {c.text}" for c in chunks])
    retriever = PolicyRetriever(chunks=chunks, embedder=embedder, confidence_threshold=0.35)

    # Exact policy section term
    exact = retriever.retrieve("Section 3.2 restocking fee", top_k=3)
    assert exact.abstain is False
    assert "bm25-rrf" in exact.backend
    assert any(
        r.document_id == "refund_policy" and r.section == "3.2"
        for r in exact.results
    )
    assert exact.results[0].rrf_score > 0.0

    # Semantic query
    semantic = retriever.retrieve("defective product exempt from restocking fee", top_k=3)
    assert semantic.abstain is False
    assert semantic.results[0].document_id == "refund_addendum_2026"
    assert semantic.results[0].rrf_score > 0.0

    # Unknown query still abstains
    unknown = retriever.retrieve("cryogenic storage warranty in Antarctica", top_k=3)
    assert unknown.abstain is True
    assert unknown.top_score < unknown.threshold
