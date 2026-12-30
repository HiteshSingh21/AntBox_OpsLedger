---
document_id: shipping_sla
effective_from: 2025-01-01
category: shipping
priority: standard
---

# Shipping Service Level Agreement (SLA)

## Section 1.1: Dispatch and Transit Targets
Standard orders are dispatched within 2 business days of order creation. Gold and Enterprise orders receive priority fulfillment within 1 business day.

## Section 2.1: Carrier Delivery Windows
- Domestic ground shipments (`UPS`, `FedEx`, `USPS`, `CanadaPost`): 3 to 5 business days.
- Regional express shipments (`DHL`, `DPD`, `Ninjavan`, `Yamato`): 2 to 4 business days.
- Freight shipments (`FedEx Freight`, `DHL Freight`): 5 to 7 business days.

## Section 3.1: Late Delivery Remedies
If a shipment remains in `in_transit` status more than 5 business days past its carrier SLA window, the customer may request shipment investigation or order cancellation subject to `cancellation_policy` Section 2.1.

## Section 4.1: Delivery Confirmation
A shipment is considered delivered when `shipments.status = 'delivered'` and `delivered_at` is populated. All post-delivery refund windows are anchored to `delivered_at`.
