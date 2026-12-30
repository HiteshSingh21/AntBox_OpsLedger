"""Evaluation suite: policy precedence and conflict resolution (3 cases)."""

from datetime import date
from decimal import Decimal

from app.services.policy_engine import resolve_policy


def test_eval_standard_vs_enterprise() -> None:
    std = resolve_policy(
        {"tier": "Standard", "is_defective": False, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 12, 15),
    )
    ent = resolve_policy(
        {"tier": "Enterprise", "is_defective": False, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 12, 15),
    )
    assert std.restocking_fee_rate == Decimal("0.10")
    assert "[Refund Policy, Section 3.2]" in std.citations
    assert ent.restocking_fee_rate == Decimal("0.00")
    assert "[Account Tier Rules, Section 4.1]" in ent.citations


def test_eval_old_policy_vs_addendum_effective_date() -> None:
    before = resolve_policy(
        {"tier": "Standard", "is_defective": True, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 11, 30),
    )
    after = resolve_policy(
        {"tier": "Standard", "is_defective": True, "fraud_flagged": False, "region": "us-east", "days_since_delivery": 5},
        as_of_date=date(2026, 12, 1),
    )
    assert before.winning_rule is None or before.winning_rule.document_id != "refund_addendum_2026"
    assert after.winning_rule is not None and after.winning_rule.document_id == "refund_addendum_2026"
    assert after.restocking_fee_rate == Decimal("0.00")


def test_eval_defective_product_exemption() -> None:
    res = resolve_policy(
        {"tier": "Standard", "is_defective": True, "fraud_flagged": False, "region": "us-west", "days_since_delivery": 7},
        as_of_date=date(2026, 12, 15),
    )
    assert res.eligible is True
    assert res.restocking_fee_rate == Decimal("0.00")
    assert "[Refund Policy Addendum (2026), Section 2.1]" in res.citations
    assert "[Refund Policy Addendum (2026), Section 2.2]" in res.citations
