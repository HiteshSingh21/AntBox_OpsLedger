---
document_id: refund_policy
effective_from: 2025-01-01
category: refunds
priority: standard
---

# Refund Policy

## Section 1.1: Purpose and Scope
This policy governs customer refund eligibility, fee deductions, and approval routing for all orders processed through OpsLedger.

## Section 2.1: General Eligibility Criteria
An order is eligible for a refund only when:
- The order has not already received a completed refund.
- The order is not flagged for fraud (`fraud_flagged = false`).
- The request is submitted within the applicable tier return window measured from `delivered_at` (or `created_at` if undelivered).

## Section 3.1: Standard Customer Refund Window
Standard-tier customers are eligible for a refund within a **14-day refund window** from the date of delivery (`delivered_at`). Refund requests submitted after 14 calendar days for Standard accounts are automatically ineligible unless an approved exception is recorded.

## Section 3.2: Non-Defective Return Restocking Fee
A **10% restocking fee** applies to all non-defective returns (`is_defective = false`). The refunded amount is calculated as `order.amount * 0.90`, unless overridden by an account-tier benefit or an active policy addendum.

## Section 4.1: Approval Thresholds
Refunds exceeding **$500.00** (or equivalent currency threshold) require manual operations approval (`approvals.status = 'approved'`) prior to execution. Refunds at or below $500.00 may be executed automatically once eligibility checks pass.
