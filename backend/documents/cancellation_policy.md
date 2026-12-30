---
document_id: cancellation_policy
effective_from: 2025-01-01
category: cancellations
priority: standard
---

# Order Cancellation Policy

## Section 1.1: Pre-Dispatch Cancellations
Orders in `processing` status with `shipments.status = 'pending'` may be cancelled immediately. Upon successful shipment cancellation, a full refund of `order.amount` is initiated with zero restocking fee.

## Section 2.1: In-Transit Cancellations
Orders with `shipments.status = 'in_transit'` cannot be cancelled directly via automated carrier intercept unless the shipment is delayed past its SLA window. Customers should wait for delivery and initiate a standard return.

## Section 3.1: Partial Failure Handling
If shipment cancellation succeeds (`shipments.status = 'cancelled'`) but the subsequent refund call fails or times out, the system must record the failed `refund_attempts` entry with the `idempotency_key` and allow safe retry without duplicating shipment cancellation.
