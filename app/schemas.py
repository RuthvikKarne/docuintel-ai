from decimal import Decimal
from pydantic import BaseModel, ConfigDict


class InvoiceFields(BaseModel):
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    supplier_tax_id: str | None = None
    purchase_order_reference: str | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    organization_id: str
    filename: str
    media_type: str
    checksum: str
    status: str
    document_type: str | None
    extracted_data: str | None
    validation_issues: str | None
    page_count: int
    error: str | None
    reviewer: str | None
    review_note: str | None
    created_at: str
