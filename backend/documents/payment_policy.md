---
document_id: payment_policy
effective_from: 2025-01-01
category: payments
priority: high
---

# Payment and Refund Execution Policy

## Section 1.1: Idempotency and Single-Refund Guarantee
Every refund execution must supply a unique `idempotency_key` recorded in `refund_attempts`. An order may have at most one `completed` refund in `refunds`, enforced at the database level.

## Section 2.1: Transient Gateway Errors
If the payment gateway returns a temporary `HTTP 503` or network timeout, the agent may retry using the same `idempotency_key` with exponential backoff.

## Section 3.1: Currency and Settlement
Refunds are issued in the original `orders.currency` (`USD`, `EUR`, `CAD`, `SGD`, `JPY`) and settle to the original payment method within 3 to 5 business days.
