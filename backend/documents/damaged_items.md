---
document_id: damaged_items
effective_from: 2025-01-01
category: damaged_items
priority: standard
---

# Damaged and Defective Items Policy

## Section 1.1: Reporting Defective or Damaged Goods
Customers receiving defective or transit-damaged products (`orders.is_defective = true`) must report the issue within their tier's refund window and provide supporting documentation (e.g., photos or RMA reference).

## Section 2.1: Verification Requirements
Support agents must verify `orders.is_defective = true` in the order record before waiving return shipping or applying defective-item fee exemptions.

## Section 3.1: Replacement vs. Refund
When inventory is available, customers may opt for an expedited replacement shipment at no cost; otherwise, a refund is processed in accordance with `refund_policy` and `refund_addendum_2026`.
