from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base, ExactDecimal

MONEY = ExactDecimal()


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # admin | preparer | approver
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    before_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    after_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class InvoiceTemplate(Base):
    __tablename__ = "invoice_templates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    numbering_format: Mapped[str] = mapped_column(String(128), nullable=False)
    fy_reset_april: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    default_currency: Mapped[str] = mapped_column(String(8), default="HKD", nullable=False)
    invoice_template_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoice_templates.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Person(Base):
    __tablename__ = "people"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    canonical_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class PersonAlias(Base):
    __tablename__ = "person_aliases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), nullable=False)
    alias_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)  # excel | timesheet | po | manual
    confirmed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class BankDetail(Base):
    __tablename__ = "bank_details"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_name: Mapped[str] = mapped_column(String(255), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(255), nullable=False)
    account_number: Mapped[str] = mapped_column(String(128), nullable=False)
    swift_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class BillingRule(Base):
    __tablename__ = "billing_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id"), nullable=True)
    person_id: Mapped[Optional[int]] = mapped_column(ForeignKey("people.id"), nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    rate_type: Mapped[str] = mapped_column(String(32), nullable=False)  # monthly | daily | days_worked
    rate_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    per_day_divisor_type: Mapped[str] = mapped_column(String(32), default="calendar_days", nullable=False)
    per_day_divisor_value: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # unknown | paid_entitlement | entitlement_plus_earned | sick_leave_only | no_deduction
    leave_rule_type: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    timesheet_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    custom_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    group_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)


class IngestedFile(Base):
    __tablename__ = "ingested_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # folder_timesheet | folder_billing | folder_po | mailbox_a | mailbox_b | manual_upload
    category: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)  # timesheet | billing_status | po
    billing_period: Mapped[Optional[str]] = mapped_column(String(7), nullable=True)  # YYYY-MM
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mime_type: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ingested", nullable=False)
    extraction_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class PODocument(Base):
    __tablename__ = "po_documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingested_file_id: Mapped[Optional[int]] = mapped_column(ForeignKey("ingested_files.id"), nullable=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    po_number: Mapped[str] = mapped_column(String(128), nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    po_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    total_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="HKD", nullable=False)
    rates_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    extraction_confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 4), nullable=True)
    verified_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class POPersonLink(Base):
    __tablename__ = "po_person_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_document_id: Mapped[int] = mapped_column(ForeignKey("po_documents.id"), nullable=False)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    rate_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY, nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)


class Timesheet(Base):
    __tablename__ = "timesheets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingested_file_id: Mapped[Optional[int]] = mapped_column(ForeignKey("ingested_files.id"), nullable=True)
    person_id: Mapped[Optional[int]] = mapped_column(ForeignKey("people.id"), nullable=True)
    billing_month: Mapped[date] = mapped_column(Date, nullable=False)
    days_worked: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    hours_worked: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    leave_days: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    leave_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)  # annual | sick | unpaid | etc.
    has_manager_signature: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extraction_confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 4), nullable=True)
    raw_extracted_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    verified_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class BillingStatusImport(Base):
    __tablename__ = "billing_status_imports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingested_file_id: Mapped[Optional[int]] = mapped_column(ForeignKey("ingested_files.id"), nullable=True)
    sheet_name: Mapped[str] = mapped_column(String(128), nullable=False)
    billing_month: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    imported_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    error_report_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class BillingStatusRow(Base):
    __tablename__ = "billing_status_rows"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("billing_status_imports.id"), nullable=False)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    person_id: Mapped[Optional[int]] = mapped_column(ForeignKey("people.id"), nullable=True)
    raw_name: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_employee_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    bill_rate: Mapped[Optional[Decimal]] = mapped_column(MONEY, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="HKD", nullable=False)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    raw_instruction_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actual_invoicing: Mapped[Optional[Decimal]] = mapped_column(MONEY, nullable=True)
    comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    raw_row_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class LeaveBalance(Base):
    __tablename__ = "leave_balances"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), nullable=False)
    leave_type: Mapped[str] = mapped_column(String(32), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    balance_days: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)  # manual | csv | lms


class AdvanceLedger(Base):
    __tablename__ = "advance_ledgers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    po_document_id: Mapped[Optional[int]] = mapped_column(ForeignKey("po_documents.id"), nullable=True)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    initial_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    remaining_balance: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class AdvanceLedgerMember(Base):
    __tablename__ = "advance_ledger_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ledger_id: Mapped[int] = mapped_column(ForeignKey("advance_ledgers.id"), nullable=False)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class AdvanceTransaction(Base):
    __tablename__ = "advance_transactions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ledger_id: Mapped[int] = mapped_column(ForeignKey("advance_ledgers.id"), nullable=False)
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"), nullable=True)
    billing_month: Mapped[date] = mapped_column(Date, nullable=False)
    amount_drawn: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    no_invoice_number_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    billing_month: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    pdf_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class InvoiceLineCalculation(Base):
    __tablename__ = "invoice_line_calculations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"), nullable=True)  # nullable for advance drawdowns with no invoice
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), nullable=False)
    billing_rule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("billing_rules.id"), nullable=True)
    po_document_id: Mapped[Optional[int]] = mapped_column(ForeignKey("po_documents.id"), nullable=True)
    timesheet_id: Mapped[Optional[int]] = mapped_column(ForeignKey("timesheets.id"), nullable=True)
    inputs_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    computed_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ValidationException(Base):
    __tablename__ = "validation_exceptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"), nullable=True)
    person_id: Mapped[Optional[int]] = mapped_column(ForeignKey("people.id"), nullable=True)
    emp_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    employee_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    client: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    billing_month: Mapped[date] = mapped_column(Date, nullable=False)
    document_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    exception_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="critical", nullable=False)  # critical | warning | info
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_location: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_blocking: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)  # open | resolved
    overridden_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    override_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    overridden_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class EmployeeRecord(Base):
    __tablename__ = "employee_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    employee_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    client: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    billing_rate: Mapped[Optional[Decimal]] = mapped_column(MONEY, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="HKD", nullable=False)
    invoicing_reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    actual_invoicing: Mapped[Optional[Decimal]] = mapped_column(MONEY, nullable=True)
    client_instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_sheet: Mapped[str] = mapped_column(String(128), nullable=False)
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    billing_period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
