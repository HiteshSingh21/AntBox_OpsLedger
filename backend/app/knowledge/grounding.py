"""Grounding verification engine for monetary figures and policy citations."""

from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any

TWO_PLACES = Decimal("0.01")

# Match currency-prefixed (₹5,000.00, $134.99, INR 4,500, EUR 500) or
# currency-suffixed (134.99 USD, 4,500.00 INR) monetary values.
_CURRENCY_PREFIX_RE = re.compile(
    r"(?:₹|\$|€|£|INR|USD|EUR|CAD|SGD|JPY)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\b([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:INR|USD|EUR|CAD|SGD|JPY)\b",
    re.IGNORECASE,
)
_CITATION_RE = re.compile(r"\[[^\[\]]+,\s*Section\s+[0-9]+(?:\.[0-9]+)*\]")

GROUNDING_FALLBACK_MESSAGE = (
    "I blocked this draft response because it contained an unverified monetary figure or "
    "policy citation. Please rely strictly on the verified backend eligibility record or "
    "escalate for human review."
)


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def extract_monetary_amounts(text: str) -> list[Decimal]:
    """Extract all monetary figures from text as quantized Decimal values (no floats)."""
    raw_matches = _CURRENCY_PREFIX_RE.findall(text) + _CURRENCY_SUFFIX_RE.findall(text)
    amounts: list[Decimal] = []
    seen: set[Decimal] = set()
    for raw in raw_matches:
        cleaned = raw.replace(",", "").strip()
        if not cleaned:
            continue
        try:
            dec = _quantize(Decimal(cleaned))
        except InvalidOperation:
            continue
        if dec not in seen:
            seen.add(dec)
            amounts.append(dec)
    return amounts


def extract_citations(text: str) -> list[str]:
    """Extract inline policy citations of the form [Title, Section X.Y]."""
    seen: set[str] = set()
    citations: list[str] = []
    for match in _CITATION_RE.findall(text):
        cleaned = match.strip()
        if cleaned not in seen:
            seen.add(cleaned)
            citations.append(cleaned)
    return citations


@dataclass
class GroundingResult:
    """Result of grounding verification against backend Decimal values and citations."""

    grounded: bool
    verified_amounts: list[str] = field(default_factory=list)
    ungrounded_amounts: list[str] = field(default_factory=list)
    verified_citations: list[str] = field(default_factory=list)
    ungrounded_citations: list[str] = field(default_factory=list)
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_grounding(
    draft_text: str,
    *,
    allowed_amounts: list[Decimal] | None = None,
    allowed_citations: list[str] | None = None,
) -> GroundingResult:
    """Verify every monetary amount and citation in draft_text against allowed sources.

    - Monetary figures are compared strictly as quantized Decimal values.
    - Citations are matched verbatim against `allowed_citations`.
    """
    allowed_dec = {_quantize(Decimal(a)) for a in (allowed_amounts or [])}
    allowed_cits = {c.strip() for c in (allowed_citations or [])}

    found_amounts = extract_monetary_amounts(draft_text)
    found_citations = extract_citations(draft_text)

    verified_amounts: list[str] = []
    ungrounded_amounts: list[str] = []
    for amt in found_amounts:
        if amt in allowed_dec:
            verified_amounts.append(str(amt))
        else:
            ungrounded_amounts.append(str(amt))

    verified_citations: list[str] = []
    ungrounded_citations: list[str] = []
    for cit in found_citations:
        if cit in allowed_cits:
            verified_citations.append(cit)
        else:
            ungrounded_citations.append(cit)

    reasons: list[str] = []
    if ungrounded_amounts:
        reasons.append(f"unverified monetary amounts: {', '.join(ungrounded_amounts)}")
    if ungrounded_citations:
        reasons.append(f"unverified citations: {', '.join(ungrounded_citations)}")

    grounded = len(reasons) == 0
    return GroundingResult(
        grounded=grounded,
        verified_amounts=verified_amounts,
        ungrounded_amounts=ungrounded_amounts,
        verified_citations=verified_citations,
        ungrounded_citations=ungrounded_citations,
        reason="; ".join(reasons) if reasons else None,
    )
