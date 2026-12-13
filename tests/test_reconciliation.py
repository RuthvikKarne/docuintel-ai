from app.reconciliation import reconcile


def fixtures():
    invoice = {
        "invoice_number": "INV-100",
        "supplier_name": "Acme Industrial",
        "purchase_order_reference": "PO-100",
        "currency": "USD",
        "subtotal": "20.00",
        "tax_amount": "0.00",
        "total_amount": "20.00",
        "line_items": [{"sku": "W-1", "description": "Steel washer", "quantity": "2", "unit_price": "10.00", "line_total": "20.00"}],
    }
    po = {
        "id": "po-1", "order_number": "PO-100", "supplier_name": "Acme Industrial",
        "currency": "USD", "tax_total": "0.00", "other_charges": "0.00",
        "source_document_id": "po-doc",
        "line_items": [{"sku": "W-1", "description": "Steel washer", "quantity": "2", "unit_price": "10.00", "tax_amount": "0.00"}],
    }
    receipt = {
        "id": "receipt-1", "receipt_number": "GR-100", "po_reference": "PO-100",
        "supplier_name": "Acme Industrial", "source_document_id": "receipt-doc",
        "line_items": [{"sku": "W-1", "description": "Steel washer", "quantity": "2"}],
    }
    return invoice, po, receipt


def test_exact_three_way_match_has_no_discrepancies_but_never_authorizes_payment():
    invoice, po, receipt = fixtures()
    report = reconcile("invoice-doc", invoice, po, receipt)
    assert report["severity"] == "none"
    assert report["issues"] == []
    assert any(match["field"].endswith(".product") for match in report["matched_fields"])
    assert report["recommended_action"] == "human_review_required"
    assert report["payment_authorized"] is False


def test_supplier_currency_quantity_and_unit_price_discrepancies_are_found():
    invoice, po, receipt = fixtures()
    invoice.update({"supplier_name": "Other Supplier", "currency": "EUR", "purchase_order_reference": "PO-999"})
    invoice["line_items"][0].update({"quantity": "5", "unit_price": "12.00", "line_total": "60.00"})
    invoice.update({"subtotal": "60.00", "total_amount": "60.00"})
    receipt["line_items"][0]["quantity"] = "3"
    report = reconcile("invoice-doc", invoice, po, receipt)
    codes = {issue["code"] for issue in report["issues"]}
    assert {"supplier_mismatch", "currency_mismatch", "purchase_order_reference_mismatch", "invoice_quantity_exceeds_order", "invoice_quantity_exceeds_delivery", "unit_price_mismatch"} <= codes
    assert report["severity"] == "high"


def test_missing_delivery_and_duplicate_invoice_are_review_signals():
    invoice, po, _ = fixtures()
    report = reconcile("invoice-doc", invoice, po, None, duplicate_invoice_document_id="prior-invoice")
    codes = {issue["code"] for issue in report["issues"]}
    assert {"delivery_receipt_missing", "duplicate_invoice"} <= codes
    assert report["recommended_action"] == "human_review_required"


def test_semantic_similarity_only_proposes_a_candidate_for_human_confirmation():
    invoice, po, receipt = fixtures()
    invoice["line_items"][0].pop("sku")
    invoice["line_items"][0]["description"] = "Steel washer kit"
    po["line_items"][0]["description"] = "Steel washer set"
    report = reconcile("invoice-doc", invoice, po, receipt)
    candidates = [issue for issue in report["issues"] if issue["code"] == "semantic_product_candidate"]
    assert candidates
    assert candidates[0]["requires_human_confirmation"] is True
    assert not any(match.get("field") == "line_items[0].product" for match in report["matched_fields"])


def test_partial_invoice_is_not_compared_against_full_order_total():
    invoice, po, receipt = fixtures()
    invoice["line_items"][0].update({"quantity": "2", "unit_price": "10.00", "line_total": "20.00"})
    invoice["subtotal"], invoice["total_amount"] = "20.00", "20.00"
    po["line_items"][0]["quantity"] = "5"
    receipt["line_items"][0]["quantity"] = "3"
    report = reconcile("invoice-doc", invoice, po, receipt)
    codes = {issue["code"] for issue in report["issues"]}
    assert "partial_delivery" in codes
    assert "invoice_total_vs_order_mismatch" not in codes


def test_conflicting_skus_are_not_silently_matched_by_description():
    invoice, po, receipt = fixtures()
    invoice["line_items"][0]["sku"] = "WRONG"
    po["line_items"][0]["sku"] = "W-1"
    receipt["line_items"][0]["sku"] = "W-1"
    report = reconcile("invoice-doc", invoice, po, receipt)
    codes = {issue["code"] for issue in report["issues"]}
    assert "unrecognized_purchase_order_line" in codes
    assert "line_missing_from_delivery" in codes
