"""Deterministic document pipeline with optional OCR fallback."""
from decimal import Decimal, InvalidOperation
import io
import json
import re
import shutil
import subprocess

from app.config import get_settings
from app.schemas import InvoiceFields


def extract_pdf(path: str) -> tuple[str, int]:
    import fitz
    doc = fitz.open(path)
    pages, count = [], len(doc)
    for page in doc:
        text = page.get_text("text").strip()
        if len(text) < 20 and get_settings().ocr_enabled and shutil.which("tesseract"):
            try:
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                from PIL import Image
                text = subprocess.run(["tesseract", "stdin", "stdout"], input=_pix_to_png(pix), capture_output=True, check=True).stdout.decode("utf-8", "replace").strip()
            except Exception:
                text = text or ""
        pages.append(f"[Page {page.number + 1}]\n{text}")
    return "\n\n".join(pages), count


def _pix_to_png(pix) -> bytes:
    return pix.tobytes("png")


def extract_image(path: str) -> tuple[str, int]:
    if not get_settings().ocr_enabled or not shutil.which("tesseract"):
        return "", 1
    result = subprocess.run(["tesseract", path, "stdout"], capture_output=True, check=True, timeout=90)
    return result.stdout.decode("utf-8", "replace").strip(), 1


def classify(text: str) -> str:
    t = text.lower()
    signals = {
        "invoice": ("invoice", "bill to", "amount due", "invoice no"),
        "purchase_order": ("purchase order", "purchase order no", "po number"),
        "delivery_receipt": ("delivery receipt", "proof of delivery", "delivered to"),
        "expense_receipt": ("receipt", "total paid", "change due"),
        "credit_note": ("credit note", "credit memo"),
    }
    scores = {label: sum(term in t for term in terms) for label, terms in signals.items()}
    label, score = max(scores.items(), key=lambda item: item[1])
    return label if score else "unknown"


def _money(pattern: str, text: str) -> Decimal | None:
    m = re.search(pattern, text, re.I | re.M)
    if not m:
        return None
    raw = m.group(1).replace(",", "").strip()
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def extract_invoice(text: str) -> dict:
    fields = InvoiceFields(
        invoice_number=_first(r"(?:invoice\s*(?:no\.?|number|#)\s*[:#-]?\s*)([A-Z0-9][A-Z0-9\-/]+)", text),
        invoice_date=_first(r"(?:invoice\s+date|date)\s*[:#-]?\s*(\d{1,4}[/-]\d{1,2}[/-]\d{1,4})", text),
        supplier_name=_first(r"(?:supplier|vendor)\s*(?:name)?\s*[:#-]\s*([^\n]+)", text),
        supplier_tax_id=_first(r"(?:GSTIN|GST\s*(?:IN)?|tax\s*id)\s*[:#-]?\s*([A-Z0-9]{8,20})", text),
        purchase_order_reference=_first(r"(?:purchase\s*order\b|(?<![A-Z0-9])PO(?![A-Z0-9]))\s*(?:no\.?|number|#|ref(?:erence)?)?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-/]+)", text),
        currency=_currency(text),
        subtotal=_money(r"(?:sub\s*total|subtotal)\s*[: ]\s*(?:INR|USD|EUR|₹|\$)?\s*([\d,]+(?:\.\d{1,2})?)", text),
        tax_amount=_money(r"(?:tax|GST|VAT)\s*(?:amount)?\s*[: ]\s*(?:INR|USD|EUR|₹|\$)?\s*([\d,]+(?:\.\d{1,2})?)", text),
        total_amount=_money(r"(?:grand\s*total|\btotal\s*amount\b|amount\s*due|(?<!sub )\btotal\b)\s*[: ]\s*(?:INR|USD|EUR|₹|\$)?\s*([\d,]+(?:\.\d{1,2})?)", text),
    )
    return json.loads(fields.model_dump_json())


def _first(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, re.I | re.M)
    return m.group(1).strip() if m else None


def _currency(text: str) -> str | None:
    t = text.upper()
    for token, code in (("₹", "INR"), ("INR", "INR"), ("USD", "USD"), ("$", "USD"), ("EUR", "EUR"), ("€", "EUR")):
        if token in t:
            return code
    return None


def validate_invoice(data: dict, existing_numbers: set[str] | None = None) -> list[dict]:
    issues: list[dict] = []
    required = ("invoice_number", "invoice_date", "supplier_name", "currency", "total_amount")
    for field in required:
        if not data.get(field):
            issues.append({"code": "missing_field", "field": field, "severity": "review", "message": f"Missing {field.replace('_', ' ')}."})
    subtotal, tax, total = (data.get(k) for k in ("subtotal", "tax_amount", "total_amount"))
    if subtotal is not None and tax is not None and total is not None:
        if abs(Decimal(str(subtotal)) + Decimal(str(tax)) - Decimal(str(total))) > Decimal("0.02"):
            issues.append({"code": "total_mismatch", "field": "total_amount", "severity": "high", "message": "Subtotal plus tax does not match the invoice total (tolerance 0.02)."})
    if data.get("invoice_number") and data["invoice_number"] in (existing_numbers or set()):
        issues.append({"code": "duplicate_invoice_number", "field": "invoice_number", "severity": "high", "message": "An invoice with this number already exists in the organization."})
    return issues
