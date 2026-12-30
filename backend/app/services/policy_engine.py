"""Deterministic policy engine resolver (no LLM calls)."""

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.knowledge.citations import format_citation


class PolicyRule(BaseModel):
    """Structured representation of a single operational policy rule."""

    rule_id: str
    document_id: str
    section: str
    effective_from: date
    effective_until: date | None = None
    priority: int = 100
    conditions: dict[str, Any] = Field(default_factory=dict)
    action: dict[str, Any] = Field(default_factory=dict)
    overrides: list[str] = Field(default_factory=list)


class PolicyDecision(BaseModel):
    """Deterministic output returned by the policy resolver."""

    winning_rule: PolicyRule | None
    restocking_fee_rate: Decimal
    eligible: bool
    citations: list[str] = Field(default_factory=list)
    evaluation_trace: list[str] = Field(default_factory=list)


DEFAULT_POLICY_RULES: list[PolicyRule] = [
    PolicyRule(
        rule_id="refund_policy_3_1",
        document_id="refund_policy",
        section="3.1",
        effective_from=date(2025, 1, 1),
        priority=10,
        conditions={"tier": "Standard", "max_days_since_delivery": 14},
        action={"eligible": True, "refund_window_days": 14},
    ),
    PolicyRule(
        rule_id="refund_policy_3_2",
        document_id="refund_policy",
        section="3.2",
        effective_from=date(2025, 1, 1),
        priority=20,
        conditions={"is_defective": False},
        action={"eligible": True, "restocking_fee_rate": "0.10"},
    ),
    PolicyRule(
        rule_id="regional_eu_cooling_off",
        document_id="regional_exceptions",
        section="1.1",
        effective_from=date(2025, 1, 1),
        priority=30,
        conditions={"region_in": ["eu-central", "eu-west"], "max_days_since_delivery": 14},
        action={"eligible": True, "refund_window_days": 14, "regional_exception": "eu_cooling_off"},
    ),
    PolicyRule(
        rule_id="account_tiers_3_1_gold",
        document_id="account_tiers",
        section="3.1",
        effective_from=date(2025, 1, 1),
        priority=40,
        conditions={"tier": "Gold"},
        action={"eligible": True, "refund_window_days": 30, "restocking_fee_rate": "0.05"},
    ),
    PolicyRule(
        rule_id="account_tiers_4_1",
        document_id="account_tiers",
        section="4.1",
        effective_from=date(2025, 1, 1),
        priority=80,
        conditions={"tier": "Enterprise"},
        action={"eligible": True, "refund_window_days": 60, "restocking_fee_rate": "0.00"},
    ),
    PolicyRule(
        rule_id="refund_addendum_2026_2_1",
        document_id="refund_addendum_2026",
        section="2.1",
        effective_from=date(2026, 12, 1),
        priority=85,
        conditions={"is_defective": True},
        action={"eligible": True, "restocking_fee_rate": "0.00"},
    ),
    PolicyRule(
        rule_id="refund_addendum_2026_2_2",
        document_id="refund_addendum_2026",
        section="2.2",
        effective_from=date(2026, 12, 1),
        priority=90,
        conditions={"is_defective": True},
        action={"eligible": True, "restocking_fee_rate": "0.00"},
        overrides=["refund_policy_3_2"],
    ),
    PolicyRule(
        rule_id="fraud_escalation_1_1",
        document_id="fraud_escalation",
        section="1.1",
        effective_from=date(2025, 1, 1),
        priority=100,
        conditions={"fraud_flagged": True},
        action={"eligible": False, "restocking_fee_rate": "0.00", "reason": "fraud_hold"},
    ),
]


def _is_rule_effective_on(rule: PolicyRule, as_of: date) -> bool:
    """Step 1: Check effective_from <= as_of <= effective_until."""
    if as_of < rule.effective_from:
        return False
    if rule.effective_until is not None and as_of > rule.effective_until:
        return False
    return True


def _is_rule_active(rule: PolicyRule) -> bool:
    """Step 2: Check whether rule is marked active (defaults to True)."""
    return bool(rule.conditions.get("active", True))


def _matches_conditions(rule: PolicyRule, context: dict[str, Any]) -> bool:
    """Check all non-meta conditions against the evaluation context."""
    for key, expected in rule.conditions.items():
        if key == "active":
            continue
        if key == "region_in":
            if context.get("region") not in expected:
                return False
        elif key == "max_days_since_delivery":
            days = context.get("days_since_delivery")
            if days is not None and days > expected:
                return False
        else:
            if context.get(key) != expected:
                return False
    return True


def resolve_policy(
    context: dict[str, Any],
    rules: list[PolicyRule] | None = None,
    as_of_date: date | None = None,
) -> PolicyDecision:
    """Deterministically evaluate policy rules in strict precedence order.

    Evaluation order:
      1) Check effective date
      2) Check whether rule is active
      3) Check explicit overrides (e.g. refund_addendum_2026 §2.2 overrides refund_policy §3.2)
      4) Check customer tier exceptions (account_tiers §4.1 for Enterprise)
      5) Check regional exceptions
      6) Return winning rule, computed restocking fee rate, and supporting citations
    """
    effective_date = as_of_date or date.today()
    candidate_rules = list(rules) if rules is not None else list(DEFAULT_POLICY_RULES)
    trace: list[str] = []

    # 1) Filter by effective date
    date_valid = [r for r in candidate_rules if _is_rule_effective_on(r, effective_date)]
    trace.append(f"Step 1 (effective_date={effective_date.isoformat()}): {len(date_valid)}/{len(candidate_rules)} rules valid.")

    # 2) Filter by active status
    active_rules = [r for r in date_valid if _is_rule_active(r)]
    trace.append(f"Step 2 (active check): {len(active_rules)}/{len(date_valid)} rules active.")

    # Match conditions for the given order/account context
    matched = [r for r in active_rules if _matches_conditions(r, context)]

    # Hard block: fraud hold takes immediate precedence
    fraud_rules = [r for r in matched if r.action.get("reason") == "fraud_hold"]
    if fraud_rules:
        winner = max(fraud_rules, key=lambda r: r.priority)
        citations = [format_citation(winner.document_id, winner.section)]
        trace.append(f"Fraud hold triggered by {winner.rule_id}.")
        return PolicyDecision(
            winning_rule=winner,
            restocking_fee_rate=Decimal("0.00"),
            eligible=False,
            citations=citations,
            evaluation_trace=trace,
        )

    # 3) Apply explicit overrides among matched rules
    overridden_ids: set[str] = set()
    for rule in matched:
        for target_id in rule.overrides:
            overridden_ids.add(target_id)
    if overridden_ids:
        trace.append(f"Step 3 (explicit overrides): suppressed {sorted(overridden_ids)}.")
        matched = [r for r in matched if r.rule_id not in overridden_ids]
    else:
        trace.append("Step 3 (explicit overrides): none triggered.")

    # Check if defective override rule matched
    override_winners = [r for r in matched if r.overrides]
    tier_rules = [r for r in matched if r.document_id == "account_tiers"]
    regional_rules = [r for r in matched if r.document_id == "regional_exceptions"]

    winning_rule: PolicyRule | None = None
    supporting: list[PolicyRule] = list(matched)

    # 3b) Explicit override winner (e.g. refund_addendum_2026 §2.2 for defective items)
    if override_winners:
        winning_rule = max(override_winners, key=lambda r: (r.priority, r.effective_from))
        trace.append(f"Step 3 (override winner): {winning_rule.rule_id}.")

    # 4) Customer tier exceptions (account_tiers §4.1 for Enterprise)
    if tier_rules:
        best_tier = max(tier_rules, key=lambda r: (r.priority, r.effective_from))
        trace.append(f"Step 4 (tier exception): matched {best_tier.rule_id}.")
        if winning_rule is None or best_tier.action.get("restocking_fee_rate") == "0.00":
            winning_rule = best_tier
    else:
        trace.append("Step 4 (tier exception): none matched.")

    # 5) Regional exceptions
    if regional_rules:
        best_regional = max(regional_rules, key=lambda r: (r.priority, r.effective_from))
        trace.append(f"Step 5 (regional exception): matched {best_regional.rule_id}.")
        if winning_rule is None:
            winning_rule = best_regional
    else:
        trace.append("Step 5 (regional exception): none matched.")

    # 6) Fallback to highest-priority remaining matched rule
    if winning_rule is None and matched:
        winning_rule = max(matched, key=lambda r: (r.priority, r.effective_from))
        trace.append(f"Step 6 (fallback winner): {winning_rule.rule_id}.")

    if winning_rule is None:
        return PolicyDecision(
            winning_rule=None,
            restocking_fee_rate=Decimal("0.10"),
            eligible=False,
            citations=[],
            evaluation_trace=trace,
        )

    fee_raw = winning_rule.action.get("restocking_fee_rate", "0.10")
    fee_rate = Decimal(str(fee_raw))
    eligible = bool(winning_rule.action.get("eligible", True))

    # Deduplicated citations with winning rule first
    ordered_for_citations = [winning_rule] + [r for r in supporting if r.rule_id != winning_rule.rule_id]
    citations: list[str] = []
    for r in ordered_for_citations:
        cit = format_citation(r.document_id, r.section)
        if cit not in citations:
            citations.append(cit)

    trace.append(f"Step 6 (result): winner={winning_rule.rule_id}, fee={fee_rate}, eligible={eligible}.")
    return PolicyDecision(
        winning_rule=winning_rule,
        restocking_fee_rate=fee_rate,
        eligible=eligible,
        citations=citations,
        evaluation_trace=trace,
    )
