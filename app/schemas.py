from decimal import Decimal
import re
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisterRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=150)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError("Enter a valid email address.")
        return email


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class EmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError("Enter a valid email address.")
        return email


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=128)
    role: str = "reviewer"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError("Enter a valid email address.")
        return email


class UserOut(BaseModel):
    id: str
    email: str
    role: str
    organization_id: str
    organization_name: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class ProcessingJobOut(BaseModel):
    id: str
    document_id: str
    status: str
    attempt_count: int
    max_attempts: int
    last_error: str | None
    created_at: str
    updated_at: str


class PurchaseOrderLineIn(BaseModel):
    sku: str | None = Field(default=None, max_length=100)
    description: str = Field(min_length=1, max_length=1000)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0)

    @field_validator("sku", "description")
    @classmethod
    def clean_text(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Value cannot be blank.")
        return value


class DeliveryReceiptLineIn(BaseModel):
    sku: str | None = Field(default=None, max_length=100)
    description: str = Field(min_length=1, max_length=1000)
    quantity: Decimal = Field(gt=0)

    @field_validator("sku", "description")
    @classmethod
    def clean_text(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Value cannot be blank.")
        return value


class PurchaseOrderCreate(BaseModel):
    order_number: str = Field(min_length=1, max_length=100)
    supplier_name: str = Field(min_length=1, max_length=255)
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    order_date: str | None = Field(default=None, max_length=20)
    tax_total: Decimal = Field(default=Decimal("0"), ge=0)
    other_charges: Decimal = Field(default=Decimal("0"), ge=0)
    source_document_id: str | None = None
    line_items: list[PurchaseOrderLineIn] = Field(min_length=1, max_length=500)

    @field_validator("order_number", "supplier_name")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank.")
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()


class DeliveryReceiptCreate(BaseModel):
    receipt_number: str = Field(min_length=1, max_length=100)
    po_reference: str = Field(min_length=1, max_length=100)
    supplier_name: str = Field(min_length=1, max_length=255)
    delivery_date: str | None = Field(default=None, max_length=20)
    source_document_id: str | None = None
    line_items: list[DeliveryReceiptLineIn] = Field(min_length=1, max_length=500)

    @field_validator("receipt_number", "po_reference", "supplier_name")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank.")
        return value


class ReconcileRequest(BaseModel):
    invoice_document_id: str
    purchase_order_id: str | None = None
    delivery_receipt_id: str | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    document_type: str | None = Field(default=None, pattern=r"^(invoice|purchase_order|delivery_receipt|expense_receipt|credit_note|unknown)$")

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be blank.")
        return value


class ReconciliationRunOut(BaseModel):
    id: str
    invoice_document_id: str
    purchase_order_id: str | None
    delivery_receipt_id: str | None
    report: dict
    created_at: str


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
