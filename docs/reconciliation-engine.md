# Reconciliation engine (planned)

Three-way purchase order, delivery receipt, and invoice reconciliation is not implemented yet. The intended engine uses exact supplier, PO, product ID, currency, and invoice identifiers first. It compares ordered/delivered/invoiced quantities, prices, tax, and totals with configured Decimal tolerances. Semantic product matching can propose candidates for review but cannot alone clear a discrepancy or authorize payment. Reports will include matched and mismatched fields, missing evidence, severity, citations, and a review action.
