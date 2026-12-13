from decimal import Decimal

from app.processing import classify, extract_invoice, validate_invoice
from app.auth import create_access_token, hash_password, verify_password, _token_user_id
import uuid


def test_classification_has_unknown_fallback():
    assert classify("random memo with no financial terms") == "unknown"
    assert classify("INVOICE NO: A-10 Amount Due INR 120.00") == "invoice"


def test_invoice_extraction_and_decimal_validation():
    text = """INVOICE\nSupplier: Northwind Supplies\nInvoice No: INV-104\nInvoice Date: 2026-05-04\nPO Number: PO-8\nCurrency: INR\nSubtotal: 100.00\nGST: 18.00\nGrand Total: 118.00"""
    data = extract_invoice(text)
    assert data["invoice_number"] == "INV-104"
    assert data["subtotal"] == "100.00"
    assert validate_invoice(data) == []


def test_financial_mismatch_and_missing_values_are_review_signals():
    issues = validate_invoice({"subtotal": Decimal("10.00"), "tax_amount": Decimal("1.00"), "total_amount": Decimal("12.50")})
    assert {i["code"] for i in issues} >= {"missing_field", "total_mismatch"}


def test_unknown_information_is_not_invented():
    data = extract_invoice("INVOICE\nWe appreciate your business")
    assert data["invoice_number"] is None
    assert data["total_amount"] is None


def test_password_hash_and_signed_access_token():
    password_hash = hash_password("a secure test password")
    assert password_hash.startswith("scrypt$")
    assert verify_password("a secure test password", password_hash)
    assert not verify_password("incorrect password", password_hash)
    user_id = str(uuid.uuid4())
    token = create_access_token(user_id)
    assert _token_user_id(token) == user_id
    payload, _ = token.split(".", 1)
    tampered = payload[:-1] + ("A" if payload[-1] != "A" else "B")
    assert _token_user_id(f"{tampered}.{token.split('.')[1]}") is None
