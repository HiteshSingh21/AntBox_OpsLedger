"""Citation formatting helpers for policy chunks and policy rules."""

from typing import Any

DOCUMENT_TITLES: dict[str, str] = {
    "refund_policy": "Refund Policy",
    "shipping_sla": "Shipping SLA",
    "fraud_escalation": "Fraud Escalation Policy",
    "warranty_policy": "Warranty Policy",
    "regional_exceptions": "Regional Exceptions",
    "account_tiers": "Account Tier Rules",
    "cancellation_policy": "Cancellation Policy",
    "damaged_items": "Damaged Items Policy",
    "payment_policy": "Payment Policy",
    "refund_addendum_2026": "Refund Policy Addendum (2026)",
}


def get_document_title(document_id: str) -> str:
    """Return a human-readable title for a policy document_id."""
    if document_id in DOCUMENT_TITLES:
        return DOCUMENT_TITLES[document_id]
    return document_id.replace("_", " ").title()


def normalize_section_label(section: str) -> str:
    """Normalize a section identifier (e.g. '4.1' or 'Section 4.1: Title') to 'Section 4.1'."""
    cleaned = section.strip()
    if ":" in cleaned:
        cleaned = cleaned.split(":", 1)[0].strip()
    if cleaned.lower().startswith("section "):
        return f"Section {cleaned[8:].strip()}"
    return f"Section {cleaned}"


def format_citation(document_id: str, section: str) -> str:
    """Format an inline policy citation, e.g. '[Account Tier Rules, Section 4.1]'."""
    title = get_document_title(document_id)
    sec = normalize_section_label(section)
    return f"[{title}, {sec}]"


def format_chunk_citation(chunk: dict[str, Any]) -> str:
    """Format an inline citation from a retrieved chunk metadata dict."""
    return format_citation(
        document_id=str(chunk.get("document_id", "unknown")),
        section=str(chunk.get("section", "0.0")),
    )


def format_citations_list(items: list[dict[str, Any]]) -> list[str]:
    """Format and deduplicate inline citations while preserving order."""
    seen: set[str] = set()
    formatted: list[str] = []
    for item in items:
        cit = format_chunk_citation(item)
        if cit not in seen:
            seen.add(cit)
            formatted.append(cit)
    return formatted
