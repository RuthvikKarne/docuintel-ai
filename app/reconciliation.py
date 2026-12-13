"""Deterministic three-way invoice, purchase order, and receipt comparison."""
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
import re

TOLERANCE = Decimal("0.02")
_SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3}


def _decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _norm(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().casefold())


def _evidence(invoice_id: str, invoice_field: str, source_id: str | None, source_field: str) -> list[dict]:
    out = [{"document_id": invoice_id, "field": invoice_field}]
    if source_id:
        out.append({"document_id": source_id, "field": source_field})
    return out


def reconcile(invoice_document_id: str, invoice: dict, purchase_order: dict | None, receipt: dict | None, *, duplicate_invoice_document_id: str | None = None) -> dict:
    """Compare identifiers, quantities, prices, tax and totals without authorizing payment."""
    issues: list[dict] = []
    matched: list[dict] = []
    missing: list[dict] = []
    invoice_number = invoice.get("invoice_number")
    invoice_supplier = invoice.get("supplier_name")
    invoice_po_ref = invoice.get("purchase_order_reference")
    invoice_currency = invoice.get("currency")

    def issue(code: str, field: str, severity: str, message: str, evidence: list[dict], **extra):
        issues.append({"code": code, "field": field, "severity": severity, "message": message, "evidence": evidence, **extra})

    if duplicate_invoice_document_id:
        issue("duplicate_invoice", "invoice_number", "high", "An invoice with this supplier and invoice number already exists.", [
            {"document_id": invoice_document_id, "field": "invoice_number"},
            {"document_id": duplicate_invoice_document_id, "field": "invoice_number"},
        ])

    if not purchase_order:
        missing.append({"field": "purchase_order", "message": "No matching purchase order was found."})
        issue("purchase_order_missing", "purchase_order_reference", "high", "A matching purchase order is required for reconciliation.", _evidence(invoice_document_id, "purchase_order_reference", None, "order_number"))
    else:
        po_number = purchase_order.get("order_number")
        if not invoice_po_ref:
            missing.append({"field": "purchase_order_reference", "message": "Invoice has no purchase order reference."})
            issue("invoice_po_reference_missing", "purchase_order_reference", "medium", "The invoice does not state a purchase order reference.", _evidence(invoice_document_id, "purchase_order_reference", purchase_order.get("source_document_id"), "order_number"))
        elif _norm(invoice_po_ref) != _norm(po_number):
            issue("purchase_order_reference_mismatch", "purchase_order_reference", "high", "Invoice and selected purchase order references differ.", _evidence(invoice_document_id, "purchase_order_reference", purchase_order.get("source_document_id"), "order_number"), expected=po_number, actual=invoice_po_ref)
        else:
            matched.append({"field": "purchase_order_reference", "value": po_number, "evidence": _evidence(invoice_document_id, "purchase_order_reference", purchase_order.get("source_document_id"), "order_number")})

        if _norm(invoice_supplier) != _norm(purchase_order.get("supplier_name")):
            issue("supplier_mismatch", "supplier_name", "high", "Invoice supplier does not match the purchase order supplier.", _evidence(invoice_document_id, "supplier_name", purchase_order.get("source_document_id"), "supplier_name"), expected=purchase_order.get("supplier_name"), actual=invoice_supplier)
        else:
            matched.append({"field": "supplier_name", "value": invoice_supplier, "evidence": _evidence(invoice_document_id, "supplier_name", purchase_order.get("source_document_id"), "supplier_name")})

        if invoice_currency and _norm(invoice_currency) != _norm(purchase_order.get("currency")):
            issue("currency_mismatch", "currency", "high", "Invoice and purchase order currencies differ.", _evidence(invoice_document_id, "currency", purchase_order.get("source_document_id"), "currency"), expected=purchase_order.get("currency"), actual=invoice_currency)
        elif invoice_currency:
            matched.append({"field": "currency", "value": invoice_currency, "evidence": _evidence(invoice_document_id, "currency", purchase_order.get("source_document_id"), "currency")})
        else:
            missing.append({"field": "currency", "message": "Invoice currency is missing."})

    if not receipt:
        missing.append({"field": "delivery_receipt", "message": "No delivery receipt was matched to the purchase order."})
        issue("delivery_receipt_missing", "delivery_receipt", "high", "A delivery receipt is required before invoice quantities can be verified.", [{"document_id": invoice_document_id, "field": "line_items"}])
    elif purchase_order:
        if _norm(receipt.get("po_reference")) != _norm(purchase_order.get("order_number")):
            issue("receipt_po_reference_mismatch", "po_reference", "high", "Delivery receipt references a different purchase order.", _evidence(invoice_document_id, "purchase_order_reference", receipt.get("source_document_id"), "po_reference"), expected=purchase_order.get("order_number"), actual=receipt.get("po_reference"))
        if _norm(receipt.get("supplier_name")) != _norm(purchase_order.get("supplier_name")):
            issue("receipt_supplier_mismatch", "supplier_name", "high", "Delivery receipt supplier does not match the purchase order supplier.", _evidence(invoice_document_id, "supplier_name", receipt.get("source_document_id"), "supplier_name"), expected=purchase_order.get("supplier_name"), actual=receipt.get("supplier_name"))

    po_lines = purchase_order.get("line_items", []) if purchase_order else []
    receipt_lines = receipt.get("line_items", []) if receipt else []
    used_po: set[int] = set()
    used_receipt: set[int] = set()
    used_receipt_for_order: set[int] = set()
    invoiced_quantity_by_po: dict[int, Decimal] = {}
    invoice_lines = invoice.get("line_items") or []
    invoice_subtotal = Decimal("0")
    subtotal_known = bool(invoice_lines)

    def exact_match(line: dict, candidates: list[dict], used: set[int]) -> int | None:
        sku = _norm(line.get("sku"))
        desc = _norm(line.get("description"))
        exact = [i for i, candidate in enumerate(candidates) if i not in used and (
            (sku and _norm(candidate.get("sku")) == sku)
            or (desc and _norm(candidate.get("description")) == desc and (not sku or not _norm(candidate.get("sku"))))
        )]
        return exact[0] if len(exact) == 1 else None

    def fuzzy_candidate(line: dict, candidates: list[dict], used: set[int]) -> tuple[int, float] | None:
        sku = _norm(line.get("sku"))
        desc = _norm(line.get("description"))
        if not desc:
            return None
        scores = [(i, SequenceMatcher(None, desc, _norm(candidate.get("description"))).ratio()) for i, candidate in enumerate(candidates) if i not in used and _norm(candidate.get("description")) and not (sku and _norm(candidate.get("sku")) and sku != _norm(candidate.get("sku")))]
        if not scores:
            return None
        best = max(scores, key=lambda item: item[1])
        return best if best[1] >= 0.72 else None

    for index, inv_line in enumerate(invoice_lines):
        quantity = _decimal(inv_line.get("quantity"))
        unit_price = _decimal(inv_line.get("unit_price"))
        line_total = _decimal(inv_line.get("line_total"))
        if quantity is not None and unit_price is not None:
            expected_line_total = quantity * unit_price
            invoice_subtotal += expected_line_total
            if line_total is not None and abs(line_total - expected_line_total) > TOLERANCE:
                issue("invoice_line_total_mismatch", f"line_items[{index}].line_total", "high", "Invoice line total does not equal quantity multiplied by unit price.", [{"document_id": invoice_document_id, "field": f"line_items[{index}]"}], expected=str(expected_line_total), actual=str(line_total))
        else:
            subtotal_known = False
            missing.append({"field": f"line_items[{index}]", "message": "Invoice line is missing quantity or unit price."})

        po_index = exact_match(inv_line, po_lines, used_po) if purchase_order else None
        if po_index is None and purchase_order:
            candidate = fuzzy_candidate(inv_line, po_lines, used_po)
            if candidate:
                candidate_index, similarity = candidate
                issue("semantic_product_candidate", f"line_items[{index}]", "medium", "A product description is similar to a purchase order item; confirm the match manually. Similarity is only a review aid.", _evidence(invoice_document_id, f"line_items[{index}]", purchase_order.get("source_document_id"), f"line_items[{candidate_index}]"), candidate_description=po_lines[candidate_index].get("description"), heuristic_similarity=round(similarity, 3), requires_human_confirmation=True)
            else:
                issue("unrecognized_purchase_order_line", f"line_items[{index}]", "high", "Invoice line does not exactly match a purchase order item.", _evidence(invoice_document_id, f"line_items[{index}]", purchase_order.get("source_document_id"), "line_items"), description=inv_line.get("description"), sku=inv_line.get("sku"))
        elif po_index is not None:
            used_po.add(po_index)
            po_line = po_lines[po_index]
            matched.append({"field": f"line_items[{index}].product", "value": po_line.get("sku") or po_line.get("description"), "evidence": _evidence(invoice_document_id, f"line_items[{index}]", purchase_order.get("source_document_id"), f"line_items[{po_index}]")})
            if _norm(inv_line.get("sku")) and _norm(po_line.get("sku")) and _norm(inv_line.get("sku")) != _norm(po_line.get("sku")):
                issue("product_identifier_mismatch", f"line_items[{index}].sku", "high", "Invoice product identifier differs from the purchase order.", _evidence(invoice_document_id, f"line_items[{index}].sku", purchase_order.get("source_document_id"), f"line_items[{po_index}].sku"), expected=po_line.get("sku"), actual=inv_line.get("sku"))
            po_quantity, po_price = _decimal(po_line.get("quantity")), _decimal(po_line.get("unit_price"))
            if quantity is not None:
                invoiced_quantity_by_po[po_index] = invoiced_quantity_by_po.get(po_index, Decimal("0")) + quantity
            if quantity is not None and po_quantity is not None and quantity > po_quantity:
                issue("invoice_quantity_exceeds_order", f"line_items[{index}].quantity", "high", "Invoiced quantity exceeds the ordered quantity.", _evidence(invoice_document_id, f"line_items[{index}].quantity", purchase_order.get("source_document_id"), f"line_items[{po_index}].quantity"), expected=str(po_quantity), actual=str(quantity))
            if unit_price is not None and po_price is not None and abs(unit_price - po_price) > TOLERANCE:
                issue("unit_price_mismatch", f"line_items[{index}].unit_price", "high", "Invoice unit price differs from the purchase order.", _evidence(invoice_document_id, f"line_items[{index}].unit_price", purchase_order.get("source_document_id"), f"line_items[{po_index}].unit_price"), expected=str(po_price), actual=str(unit_price))

        receipt_index = exact_match(inv_line, receipt_lines, used_receipt) if receipt else None
        if receipt and receipt_index is None:
            candidate = fuzzy_candidate(inv_line, receipt_lines, used_receipt)
            if candidate:
                candidate_index, similarity = candidate
                issue("semantic_receipt_candidate", f"line_items[{index}]", "medium", "A product description resembles a delivery receipt item; verify the match manually.", _evidence(invoice_document_id, f"line_items[{index}]", receipt.get("source_document_id"), f"line_items[{candidate_index}]"), candidate_description=receipt_lines[candidate_index].get("description"), heuristic_similarity=round(similarity, 3), requires_human_confirmation=True)
            else:
                issue("line_missing_from_delivery", f"line_items[{index}]", "high", "Invoice line is not present in the delivery receipt.", _evidence(invoice_document_id, f"line_items[{index}]", receipt.get("source_document_id"), "line_items"), description=inv_line.get("description"), sku=inv_line.get("sku"))
        elif receipt_index is not None:
            used_receipt.add(receipt_index)
            if _norm(inv_line.get("sku")) and _norm(receipt_lines[receipt_index].get("sku")) and _norm(inv_line.get("sku")) != _norm(receipt_lines[receipt_index].get("sku")):
                issue("receipt_product_identifier_mismatch", f"line_items[{index}].sku", "high", "Invoice product identifier differs from the delivery receipt.", _evidence(invoice_document_id, f"line_items[{index}].sku", receipt.get("source_document_id"), f"line_items[{receipt_index}].sku"), expected=receipt_lines[receipt_index].get("sku"), actual=inv_line.get("sku"))
            delivered = _decimal(receipt_lines[receipt_index].get("quantity"))
            if quantity is not None and delivered is not None and quantity > delivered:
                issue("invoice_quantity_exceeds_delivery", f"line_items[{index}].quantity", "high", "Invoiced quantity exceeds the delivered quantity.", _evidence(invoice_document_id, f"line_items[{index}].quantity", receipt.get("source_document_id"), f"line_items[{receipt_index}].quantity"), expected=str(delivered), actual=str(quantity))
            elif quantity is not None and delivered is not None and quantity < delivered:
                issue("partial_invoice", f"line_items[{index}].quantity", "low", "Invoice quantity is lower than the delivered quantity; this may be a partial invoice.", _evidence(invoice_document_id, f"line_items[{index}].quantity", receipt.get("source_document_id"), f"line_items[{receipt_index}].quantity"), delivered=str(delivered), invoiced=str(quantity))

    if purchase_order and receipt:
        for index, po_line in enumerate(po_lines):
            receipt_index = exact_match(po_line, receipt_lines, used_receipt_for_order)
            if receipt_index is None:
                continue
            used_receipt_for_order.add(receipt_index)
            if _norm(po_line.get("sku")) and _norm(receipt_lines[receipt_index].get("sku")) and _norm(po_line.get("sku")) != _norm(receipt_lines[receipt_index].get("sku")):
                issue("receipt_order_product_identifier_mismatch", f"line_items[{index}].sku", "high", "Delivery receipt product identifier differs from the purchase order.", _evidence(invoice_document_id, "line_items", receipt.get("source_document_id"), f"line_items[{receipt_index}].sku"), expected=po_line.get("sku"), actual=receipt_lines[receipt_index].get("sku"))
            ordered, delivered = _decimal(po_line.get("quantity")), _decimal(receipt_lines[receipt_index].get("quantity"))
            if ordered is not None and delivered is not None and delivered > ordered:
                issue("over_delivery", f"line_items[{index}].quantity", "high", "Delivered quantity exceeds the purchase order quantity.", _evidence(invoice_document_id, "line_items", receipt.get("source_document_id"), f"line_items[{receipt_index}].quantity"), ordered=str(ordered), delivered=str(delivered))
            elif ordered is not None and delivered is not None and delivered < ordered:
                issue("partial_delivery", f"line_items[{index}].quantity", "medium", "Delivery is partial relative to the purchase order.", _evidence(invoice_document_id, "line_items", receipt.get("source_document_id"), f"line_items[{receipt_index}].quantity"), ordered=str(ordered), delivered=str(delivered))

    if not invoice_lines:
        missing.append({"field": "line_items", "message": "Invoice line items are not available for quantity and price reconciliation."})
    invoice_subtotal_field = _decimal(invoice.get("subtotal"))
    if subtotal_known and invoice_subtotal_field is not None and abs(invoice_subtotal - invoice_subtotal_field) > TOLERANCE:
        issue("invoice_subtotal_line_sum_mismatch", "subtotal", "high", "Invoice subtotal does not match the sum of its extracted line amounts.", [{"document_id": invoice_document_id, "field": "line_items"}, {"document_id": invoice_document_id, "field": "subtotal"}], expected=str(invoice_subtotal), actual=str(invoice_subtotal_field))

    invoice_tax = _decimal(invoice.get("tax_amount"))
    full_order_invoiced = bool(po_lines) and all(
        index in used_po and invoiced_quantity_by_po.get(index) == _decimal(line.get("quantity"))
        for index, line in enumerate(po_lines)
    ) and len(used_po) == len(po_lines)
    if purchase_order and invoice_tax is not None and full_order_invoiced:
        line_taxes = sum((_decimal(line.get("tax_amount")) or Decimal("0")) for line in po_lines)
        po_tax = _decimal(purchase_order.get("tax_total")) or line_taxes
        if abs(invoice_tax - po_tax) > TOLERANCE:
            issue("tax_mismatch", "tax_amount", "medium", "Invoice tax differs from the purchase order tax amount.", _evidence(invoice_document_id, "tax_amount", purchase_order.get("source_document_id"), "tax_total"), expected=str(po_tax), actual=str(invoice_tax))

    invoice_total = _decimal(invoice.get("total_amount"))
    if invoice_total is None:
        missing.append({"field": "total_amount", "message": "Invoice total is missing."})
    if purchase_order and invoice_total is not None and full_order_invoiced:
        po_subtotal = sum((_decimal(line.get("quantity")) or Decimal("0")) * (_decimal(line.get("unit_price")) or Decimal("0")) for line in po_lines)
        line_taxes = sum((_decimal(line.get("tax_amount")) or Decimal("0")) for line in po_lines)
        po_tax = _decimal(purchase_order.get("tax_total")) or line_taxes
        expected_total = po_subtotal + po_tax + (_decimal(purchase_order.get("other_charges")) or Decimal("0"))
        if abs(invoice_total - expected_total) > TOLERANCE:
            issue("invoice_total_vs_order_mismatch", "total_amount", "high", "Invoice total differs from the purchase order extended amount and charges.", _evidence(invoice_document_id, "total_amount", purchase_order.get("source_document_id"), "total_amount"), expected=str(expected_total), actual=str(invoice_total))

    top_severity = max((item["severity"] for item in issues), key=lambda value: _SEVERITY_RANK[value], default="none")
    return {
        "invoice_document_id": invoice_document_id,
        "purchase_order_id": purchase_order.get("id") if purchase_order else None,
        "delivery_receipt_id": receipt.get("id") if receipt else None,
        "matched_fields": matched,
        "mismatched_fields": [item for item in issues if item["severity"] in {"medium", "high"}],
        "missing_information": missing,
        "issues": issues,
        "severity": top_severity,
        "recommended_action": "human_review_required",
        "payment_authorized": False,
    }
