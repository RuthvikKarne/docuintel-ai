# Three-way reconciliation

DocuIntel compares an invoice with an organization-scoped purchase order and delivery receipt. The reviewer enters or verifies structured order and receipt records, then starts reconciliation from the dashboard or API. An optional source document can be linked only when it is an approved document of the matching type.

## Comparison behavior

- Supplier and purchase-order references are normalized for whitespace and case before comparison. Currency is compared when invoice currency is present.
- Line items match on exact SKU when both records provide SKUs, or on exact normalized description when a SKU is unavailable. Quantity and unit price use `Decimal`; monetary comparisons allow a fixed 0.02 tolerance.
- Conflicting SKUs, ordered/delivered/invoiced quantity differences, price, tax, subtotal, total, missing evidence, and duplicate invoice signals are reported with severity and field-level evidence references.
- Fuzzy description similarity (threshold 0.72) creates a review candidate only. It never counts as an exact match or clears a discrepancy.
- Partial invoices are not compared against the full order total or tax. Partial delivery is reported separately.

Each saved run contains matched fields, discrepancies, missing information, issues, severity, and a recommended action. The action is always `human_review_required`; `payment_authorized` is always `false`. This module is a decision-support control, not an accounting policy engine. Configure and validate tolerances, tax rules, freight handling, and currency rounding for the intended business before use.

## API

- `POST /api/v1/purchase-orders` and `GET /api/v1/purchase-orders`
- `POST /api/v1/delivery-receipts` and `GET /api/v1/delivery-receipts`
- `POST /api/v1/reconciliation` accepts an invoice document ID and optional explicit PO/receipt IDs. Otherwise it looks up the PO by the invoice PO reference and the newest receipt for that PO.
- `GET /api/v1/reconciliation/{run_id}` reads an organization-scoped saved report.

## Known limits

Purchase order and receipt line data are currently entered as structured records; automatic extraction for those document types and immutable reviewer audit history are future work. The MVP uses SQLite and local storage. Fuzzy similarity is a simple character-sequence heuristic, not an embedding model or semantic proof.
