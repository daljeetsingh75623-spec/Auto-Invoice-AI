import re
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from .ai_normalizer import normalize_clients_with_groq
from .assistant_service import run_assistant_chat
from .email_service import build_email_preview, send_invoice_email
from .billing_engine import calculate_employee_billing
from .db import Base, SessionLocal, engine
from .ingestion import FolderIngestionProvider, get_data_dir, save_uploaded_file
from .invoice_generator import approve_invoice, finalize_invoice, prepare_invoice
from .invoice_pack import generate_invoice_pack
from .models import Client, EmployeeRecord, IngestedFile, Invoice, InvoiceLineCalculation, InvoiceTemplate, Person, ValidationException
from .parsers import parse_billing_status, parse_po, parse_timesheet
from .reconciliation import reconcile_period
from .template_manager import scan_templates_folder
from .validation_engine import resolve_exception, validate_period

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Contractor Invoicing API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _serialize_doc(doc: IngestedFile) -> dict:
    return {
        "id": doc.id,
        "source_type": doc.source_type,
        "category": doc.category,
        "billing_period": doc.billing_period,
        "filename": doc.filename,
        "sha256_hash": doc.sha256_hash,
        "file_size": doc.file_size,
        "mime_type": doc.mime_type,
        "storage_path": doc.storage_path,
        "version": doc.version,
        "received_at": doc.received_at.isoformat() if doc.received_at else None,
        "status": doc.status,
        "extraction_error": doc.extraction_error,
    }


@app.post("/api/documents/upload")
async def upload_document(
    category: str = Form(...),
    billing_period: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    content = await file.read()
    try:
        saved_path = save_uploaded_file(
            category=category,
            filename=file.filename or "",
            content=content,
            billing_period=billing_period,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    provider = FolderIngestionProvider()
    scan_res = provider.scan(db)
    return {"saved_path": str(saved_path), "scan": asdict(scan_res)}


@app.post("/api/ingestion/scan")
def scan_folders(db: Session = Depends(get_db)):
    provider = FolderIngestionProvider()
    result = provider.scan(db)
    return asdict(result)


@app.get("/api/documents")
def list_documents(
    category: Optional[str] = Query(None),
    billing_period: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(IngestedFile)
    if category:
        q = q.filter(IngestedFile.category == category)
    if billing_period:
        q = q.filter(IngestedFile.billing_period == billing_period)
    if status:
        q = q.filter(IngestedFile.status == status)
    docs = q.order_by(IngestedFile.received_at.desc(), IngestedFile.id.desc()).all()
    return [_serialize_doc(d) for d in docs]


@app.get("/api/documents/{document_id}")
def get_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.query(IngestedFile).filter(IngestedFile.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return _serialize_doc(doc)


# ---------- Invoice Template Management ----------
@app.post("/api/templates/scan")
def scan_templates(db: Session = Depends(get_db)):
    res = scan_templates_folder(db)
    return asdict(res)


@app.post("/api/templates/upload")
async def upload_template(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    filename = Path(file.filename or "").name
    ext = Path(filename).suffix.lower()
    if ext not in (".xlsx", ".xlsm", ".docx", ".pdf"):
        raise HTTPException(status_code=400, detail=f"Unsupported template format: {ext!r}")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty template file")

    tpl_dir = get_data_dir() / "templates"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    count = db.query(func.count(InvoiceTemplate.id)).scalar() or 0
    version = count + 1
    stored_path = tpl_dir / f"v{version}_{filename}"
    stored_path.write_bytes(content)

    tpl = InvoiceTemplate(
        name=f"{filename} (v{version})",
        file_path=str(stored_path),
        numbering_format="TEMPLATE_MANAGED",
        fy_reset_april=None,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return {
        "id": tpl.id,
        "name": tpl.name,
        "filename": filename,
        "format": ext.lstrip("."),
        "file_path": tpl.file_path,
        "version": version,
        "created_at": tpl.created_at.isoformat(),
    }


@app.get("/api/templates")
def list_templates(db: Session = Depends(get_db)):
    tpls = db.query(InvoiceTemplate).order_by(InvoiceTemplate.id.desc()).all()
    return [
        {
            "id": t.id,
            "name": t.name,
            "file_path": t.file_path,
            "format": Path(t.file_path).suffix.lstrip("."),
            "is_active": idx == 0,
            "created_at": t.created_at.isoformat(),
        }
        for idx, t in enumerate(tpls)
    ]


# ---------- Reconciliation & Billing Review ----------
@app.post("/api/reconciliation/run")
def run_reconciliation(
    billing_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
):
    billing_month = date.fromisoformat(f"{billing_period}-01")
    bs_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "billing_status", IngestedFile.billing_period == billing_period)
        .order_by(IngestedFile.version.desc())
        .all()
    )
    ts_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "timesheet", IngestedFile.billing_period == billing_period)
        .all()
    )
    po_docs = db.query(IngestedFile).filter(IngestedFile.category == "po").all()

    bs_records = []
    if bs_docs:
        bs_records = parse_billing_status(Path(bs_docs[0].storage_path)).records
    ts_records = []
    for d in ts_docs:
        ts_records.extend(parse_timesheet(Path(d.storage_path)).records)
    po_records = []
    for d in po_docs:
        po_records.extend(parse_po(Path(d.storage_path)).records)

    results = reconcile_period(bs_records, ts_records, po_records, billing_month)
    return {
        "billing_period": billing_period,
        "count": len(results),
        "results": [
            {
                **asdict(r),
                "bill_rate": str(r.bill_rate) if r.bill_rate is not None else None,
                "working_days": str(r.working_days) if r.working_days is not None else None,
                "leave_days": str(r.leave_days) if r.leave_days is not None else None,
            }
            for r in results
        ],
    }


@app.post("/api/billing/calculate")
def run_billing_calculations(
    billing_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    monthly_divisor: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    from decimal import Decimal, InvalidOperation

    divisor_dec: Optional[Decimal] = None
    if monthly_divisor is not None and monthly_divisor.strip() != "":
        try:
            divisor_dec = Decimal(monthly_divisor.strip())
        except InvalidOperation:
            raise HTTPException(status_code=400, detail="Invalid monthly_divisor")

    billing_month = date.fromisoformat(f"{billing_period}-01")
    bs_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "billing_status", IngestedFile.billing_period == billing_period)
        .order_by(IngestedFile.version.desc())
        .all()
    )
    ts_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "timesheet", IngestedFile.billing_period == billing_period)
        .all()
    )
    po_docs = db.query(IngestedFile).filter(IngestedFile.category == "po").all()

    bs_records = parse_billing_status(Path(bs_docs[0].storage_path)).records if bs_docs else []
    ts_records = []
    for d in ts_docs:
        ts_records.extend(parse_timesheet(Path(d.storage_path)).records)
    po_records = []
    for d in po_docs:
        po_records.extend(parse_po(Path(d.storage_path)).records)

    ts_hours_by_id = {t["emp_id"].strip(): t.get("working_hours") for t in ts_records if t.get("emp_id")}
    reconciled = reconcile_period(bs_records, ts_records, po_records, billing_month)

    calcs = []
    for r in reconciled:
        hrs = ts_hours_by_id.get(r.emp_id.strip()) if r.emp_id else None
        c = calculate_employee_billing(r, working_hours=hrs, configured_divisor=divisor_dec)
        calcs.append({
            **asdict(c),
            "bill_rate": str(c.bill_rate) if c.bill_rate is not None else None,
            "monthly_divisor": str(c.monthly_divisor) if c.monthly_divisor is not None else None,
            "working_days": str(c.working_days) if c.working_days is not None else None,
            "working_hours": str(c.working_hours) if c.working_hours is not None else None,
            "paid_leave_days": str(c.paid_leave_days),
            "unpaid_leave_days": str(c.unpaid_leave_days),
            "billable_units": str(c.billable_units) if c.billable_units is not None else None,
            "gross_amount": str(c.gross_amount) if c.gross_amount is not None else None,
            "leave_deduction": str(c.leave_deduction),
            "final_amount": str(c.final_amount) if c.final_amount is not None else None,
        })

    return {"billing_period": billing_period, "count": len(calcs), "calculations": calcs}


# ---------- Validation & Exceptions ----------
@app.post("/api/validation/run")
def run_validation(
    billing_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    monthly_divisor: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    from decimal import Decimal, InvalidOperation

    divisor_dec: Optional[Decimal] = None
    if monthly_divisor is not None and monthly_divisor.strip() != "":
        try:
            divisor_dec = Decimal(monthly_divisor.strip())
        except InvalidOperation:
            raise HTTPException(status_code=400, detail="Invalid monthly_divisor")

    billing_month = date.fromisoformat(f"{billing_period}-01")
    bs_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "billing_status", IngestedFile.billing_period == billing_period)
        .order_by(IngestedFile.version.desc())
        .all()
    )
    ts_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "timesheet", IngestedFile.billing_period == billing_period)
        .all()
    )
    po_docs = db.query(IngestedFile).filter(IngestedFile.category == "po").all()

    bs_records = parse_billing_status(Path(bs_docs[0].storage_path)).records if bs_docs else []
    ts_records = []
    for d in ts_docs:
        ts_records.extend(parse_timesheet(Path(d.storage_path)).records)
    po_records = []
    for d in po_docs:
        po_records.extend(parse_po(Path(d.storage_path)).records)

    return validate_period(db, bs_records, ts_records, po_records, billing_month, configured_divisor=divisor_dec)


@app.get("/api/validation/exceptions")
def list_exceptions(
    billing_period: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    resolution_status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(ValidationException)
    if billing_period:
        q = q.filter(ValidationException.billing_month == date.fromisoformat(f"{billing_period}-01"))
    if severity:
        q = q.filter(ValidationException.severity == severity)
    if resolution_status:
        q = q.filter(ValidationException.resolution_status == resolution_status)
    rows = q.order_by(ValidationException.created_at.desc(), ValidationException.id.desc()).all()
    return [
        {
            "id": e.id,
            "emp_id": e.emp_id,
            "employee_name": e.employee_name,
            "client": e.client,
            "billing_period": e.billing_month.strftime("%Y-%m"),
            "exception_code": e.exception_code,
            "severity": e.severity,
            "message": e.message,
            "source_filename": e.source_filename,
            "resolution_status": e.resolution_status,
            "resolution_notes": e.override_reason,
            "created_at": e.created_at.isoformat() if e.created_at else None,
            "resolved_at": e.overridden_at.isoformat() if e.overridden_at else None,
        }
        for e in rows
    ]


@app.post("/api/validation/exceptions/{exception_id}/resolve")
def resolve_exception_endpoint(
    exception_id: int,
    resolution_notes: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    try:
        exc = resolve_exception(db, exception_id, resolution_notes)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    return {"id": exc.id, "resolution_status": exc.resolution_status, "resolution_notes": exc.override_reason}


# ---------- Invoice Generation & Approval ----------
@app.get("/api/employees")
def list_employees(
    billing_period: Optional[str] = Query(None),
    client: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(EmployeeRecord).filter(EmployeeRecord.is_active.is_(True))
    if billing_period:
        q = q.filter(EmployeeRecord.billing_period == billing_period)
    if client:
        q = q.filter(EmployeeRecord.client == client)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter((EmployeeRecord.employee_name.ilike(like)) | (EmployeeRecord.employee_id.ilike(like)))
    rows = q.order_by(EmployeeRecord.client, EmployeeRecord.employee_name, EmployeeRecord.id.desc()).all()
    seen_emps: set[tuple] = set()
    unique_rows = []
    for e in rows:
        key = (e.employee_id, e.employee_name, e.client)
        if key not in seen_emps:
            seen_emps.add(key)
            unique_rows.append(e)
    return [
        {
            "id": e.id,
            "employee_id": e.employee_id,
            "employee_name": e.employee_name,
            "client": e.client,
            "location": e.location,
            "billing_rate": str(e.billing_rate) if e.billing_rate is not None else None,
            "currency": e.currency,
            "invoicing_reference": e.invoicing_reference,
            "actual_invoicing": str(e.actual_invoicing) if e.actual_invoicing is not None else None,
            "client_instructions": e.client_instructions,
            "comments": e.comments,
            "source_filename": e.source_filename,
            "source_sheet": e.source_sheet,
            "source_row": e.source_row,
            "billing_period": e.billing_period,
        }
        for e in unique_rows
    ]


@app.get("/api/employees/{emp_record_id}")
def get_employee_detail(emp_record_id: int, db: Session = Depends(get_db)):
    e = db.query(EmployeeRecord).filter(EmployeeRecord.id == emp_record_id).first()
    if not e:
        raise HTTPException(status_code=404, detail="Employee record not found")
    return {
        "id": e.id,
        "employee_id": e.employee_id,
        "employee_name": e.employee_name,
        "client": e.client,
        "location": e.location,
        "billing_rate": str(e.billing_rate) if e.billing_rate is not None else None,
        "currency": e.currency,
        "invoicing_reference": e.invoicing_reference,
        "actual_invoicing": str(e.actual_invoicing) if e.actual_invoicing is not None else None,
        "client_instructions": e.client_instructions,
        "comments": e.comments,
        "source_filename": e.source_filename,
        "source_sheet": e.source_sheet,
        "source_row": e.source_row,
        "billing_period": e.billing_period,
    }


@app.get("/api/invoices/eligible-employees")
def get_eligible_employees(
    billing_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
):
    db_emps = (
        db.query(EmployeeRecord)
        .filter(EmployeeRecord.billing_period == billing_period, EmployeeRecord.is_active.is_(True))
        .order_by(EmployeeRecord.client, EmployeeRecord.employee_name)
        .all()
    )
    if db_emps:
        client_map = normalize_clients_with_groq(e.client for e in db_emps if e.client)
        seen_db: set[tuple] = set()
        unique_db: list[dict] = []
        for e in db_emps:
            norm_client = client_map.get((e.client or "").strip(), e.client)
            key = (e.employee_id, e.employee_name, norm_client)
            if key not in seen_db:
                seen_db.add(key)
                unique_db.append({"emp_id": e.employee_id, "name": e.employee_name, "client": norm_client})
        return unique_db

    bs_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "billing_status", IngestedFile.billing_period == billing_period)
        .order_by(IngestedFile.version.desc())
        .all()
    )
    if not bs_docs:
        return []
    records = parse_billing_status(Path(bs_docs[0].storage_path)).records
    client_map = normalize_clients_with_groq(r.get("client") or "" for r in records)
    seen: set[tuple] = set()
    unique: list[dict] = []
    for r in records:
        raw_client = (r.get("client") or "").strip()
        norm_client = client_map.get(raw_client, raw_client)
        key = (r.get("emp_id"), r.get("name"), norm_client)
        if key not in seen:
            seen.add(key)
            unique.append({"emp_id": r.get("emp_id"), "name": r.get("name"), "client": norm_client})
    unique.sort(key=lambda x: ((x.get("client") or ""), (x.get("name") or "")))
    return unique


def _infer_invoice_type(client_name: str) -> Optional[str]:
    low = client_name.lower()
    if "hph" in low or "hutchison" in low:
        return "HPH"
    if "dfi" in low:
        return "DFI"
    if "watson" in low or "asw" in low:
        return "ASW"
    return None


@app.post("/api/invoices/generate")
def generate_employee_invoice(
    billing_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    emp_id: Optional[str] = Query(None),
    employee_name: Optional[str] = Query(None),
    monthly_divisor: str = Query("31"),
    bill_to_address: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    from decimal import Decimal

    billing_month = date.fromisoformat(f"{billing_period}-01")
    bs_docs = (
        db.query(IngestedFile)
        .filter(IngestedFile.category == "billing_status", IngestedFile.billing_period == billing_period)
        .order_by(IngestedFile.version.desc())
        .all()
    )
    if not bs_docs:
        raise HTTPException(status_code=400, detail=f"No Billing Status file found for {billing_period}")

    bs_records = parse_billing_status(Path(bs_docs[0].storage_path)).records
    target_bs = [
        r for r in bs_records
        if (emp_id and r.get("emp_id") == emp_id) or (not emp_id and employee_name and r.get("name") == employee_name)
    ]
    if not target_bs:
        raise HTTPException(status_code=404, detail="Employee not eligible in Billing Status for this period")

    ts_docs = db.query(IngestedFile).filter(IngestedFile.category == "timesheet", IngestedFile.billing_period == billing_period).all()
    ts_records = []
    for d in ts_docs:
        ts_records.extend(parse_timesheet(Path(d.storage_path)).records)
    po_records = []
    for d in db.query(IngestedFile).filter(IngestedFile.category == "po").all():
        po_records.extend(parse_po(Path(d.storage_path)).records)

    reconciled = reconcile_period(target_bs, ts_records, po_records, billing_month)
    rec = reconciled[0]
    ts_hours = next((t.get("working_hours") for t in ts_records if t.get("emp_id") == rec.emp_id), None)
    calc = calculate_employee_billing(rec, working_hours=ts_hours, configured_divisor=Decimal(monthly_divisor))

    missing_items = list(calc.errors)
    if any("Unknown leave" in w for w in calc.warnings):
        raise HTTPException(status_code=400, detail="Unknown leave category requiring manual review")

    # Fallback: if billing_type/PO was missing but bill_rate exists, compute monthly + unpaid leave deduction
    eff_rate = calc.bill_rate or rec.bill_rate or Decimal("0")
    eff_qty = calc.billable_units or Decimal("1")
    eff_gross = calc.gross_amount or (eff_rate * eff_qty)
    eff_leave = calc.leave_deduction
    if eff_leave == Decimal("0") and eff_rate > Decimal("0"):
        rec_words = [w for w in rec.name.lower().split() if w]
        matched_ts = [
            t for t in ts_records
            if (rec.emp_id and t.get("emp_id") == rec.emp_id)
            or (t.get("name") and len(rec_words) >= 2 and " ".join(rec_words[:2]) in t["name"].lower())
            or (t.get("name") and rec_words and t["name"].lower().startswith(rec_words[0]))
        ]
        unpaid_days = sum((t.get("leave_days") or Decimal("0")) for t in matched_ts if t.get("leave_type") == "unpaid")
        if unpaid_days > Decimal("0"):
            eff_leave = (eff_rate * unpaid_days / Decimal(monthly_divisor)).quantize(Decimal("0.01"))
    eff_final = calc.final_amount if calc.final_amount is not None else max(Decimal("0"), eff_gross - eff_leave)

    ttype = _infer_invoice_type(rec.client)
    if not ttype:
        raise HTTPException(status_code=400, detail=f"Cannot map client {rec.client!r} to HPH/DFI/ASW template")

    tpl = db.query(InvoiceTemplate).filter(InvoiceTemplate.numbering_format == ttype).order_by(InvoiceTemplate.id.desc()).first()
    if not tpl:
        raise HTTPException(status_code=400, detail=f"Template unavailable for {ttype}")

    fy_start = billing_month.year if billing_month.month >= 4 else billing_month.year - 1
    fy_str = f"{fy_start}-{str(fy_start + 1)[-2:]}"
    raw_inv_num = target_bs[0].get("invoice_number")
    if raw_inv_num:
        inv_num = re.sub(r"20\d{2}-\d{2}", fy_str, str(raw_inv_num))
    else:
        inv_num = f"{ttype}-{billing_period}-{rec.emp_id or rec.name.replace(' ', '')}"
    po_match = next((p for p in po_records if rec.po_number and p.get("po_number") == rec.po_number and (p.get("bill_to_address") or p.get("skill_set"))), None)
    if not po_match:
        rec_words = [w for w in rec.name.lower().split() if w]
        po_match = next(
            (
                p
                for p in po_records
                if (p.get("bill_to_address") or p.get("skill_set"))
                and (
                    (p.get("source") and len(rec_words) >= 2 and " ".join(rec_words[:2]) in p["source"].filename.lower())
                    or any(len(rec_words) >= 2 and " ".join(rec_words[:2]) in (e.get("name") or "").lower() for e in (p.get("employees") or []))
                )
            ),
            None,
        )
    po_addr = po_match.get("bill_to_address") if po_match else None
    po_skill = po_match.get("skill_set") if po_match else None
    effective_bill_to = bill_to_address or po_addr
    loc_raw = (target_bs[0].get("location") or "").lower()
    work_mode = "WFH" if ("wfh" in loc_raw or "work from home" in loc_raw or "home" in loc_raw) else "Onsite"
    month_label = billing_month.strftime("%B'%Y")
    third_line = f"{po_skill}- {rec.name}" if po_skill else rec.name
    item_desc = f"Service invoice for the month of {month_label}\n({work_mode})\n  {third_line}"
    leave_desc = (
        f"Less:- {unpaid_days:g} Day leave({eff_rate:g}*{unpaid_days:g}/{monthly_divisor}= {eff_leave:,.2f})"
        if eff_leave > Decimal("0")
        else None
    )
    try:
        inv = prepare_invoice(
            db=db,
            invoice_type=ttype,
            client_name=rec.client,
            billing_period=billing_period,
            invoice_number=inv_num,
            po_number=rec.po_number,
            item_description=item_desc,
            rate=eff_rate,
            qty=eff_qty,
            leave_deduction=eff_leave,
            total_amount=eff_final,
            currency=calc.currency or "",
            template_path=Path(tpl.file_path),
            bill_to_address=effective_bill_to,
            leave_description=leave_desc,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    person = db.query(Person).filter(Person.canonical_name == rec.name).first()
    if not person:
        person = Person(canonical_name=rec.name)
        db.add(person)
        db.flush()
    db.add(
        InvoiceLineCalculation(
            invoice_id=inv.id,
            person_id=person.id,
            inputs_json={"billing_period": billing_period, "rate": str(eff_rate), "leave_deduction": str(eff_leave)},
            computed_amount=eff_final,
            description=item_desc,
        )
    )
    db.commit()

    return {
        "id": inv.id,
        "emp_id": rec.emp_id,
        "employee_name": rec.name,
        "client": rec.client,
        "billing_period": billing_period,
        "po_number": rec.po_number,
        "invoice_number": inv.invoice_number,
        "gross_amount": str(eff_gross),
        "leave_deduction": str(eff_leave),
        "final_amount": str(eff_final),
        "currency": calc.currency,
        "status": inv.status,
        "pdf_path": inv.pdf_path,
        "missing": missing_items,
    }


@app.post("/api/invoices/prepare")
def prepare_invoice_endpoint(
    invoice_type: str = Query(..., pattern=r"^(HPH|DFI|ASW)$"),
    client_name: str = Query(...),
    billing_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    invoice_number: str = Query(...),
    po_number: Optional[str] = Query(None),
    item_description: str = Query("Contractor Services"),
    rate: str = Query("0"),
    qty: str = Query("1"),
    leave_deduction: str = Query("0"),
    total_amount: str = Query("0"),
    currency: str = Query("HKD"),
    db: Session = Depends(get_db),
):
    from decimal import Decimal

    billing_month = date.fromisoformat(f"{billing_period}-01")
    open_critical = (
        db.query(ValidationException)
        .filter(
            ValidationException.billing_month == billing_month,
            ValidationException.severity == "critical",
            ValidationException.resolution_status == "open",
        )
        .count()
    )
    if open_critical > 0:
        raise HTTPException(status_code=400, detail=f"Blocked: {open_critical} unresolved critical exception(s) for {billing_period}")

    tpl = (
        db.query(InvoiceTemplate)
        .filter(InvoiceTemplate.numbering_format == invoice_type)
        .order_by(InvoiceTemplate.id.desc())
        .first()
    )
    if not tpl:
        raise HTTPException(status_code=400, detail=f"No {invoice_type} template found in data/inbox/templates/")

    leave_desc = (
        f"Less:- {unpaid_days:g} Day leave({eff_rate:g}*{unpaid_days:g}/{monthly_divisor}= {eff_leave:,.2f})"
        if eff_leave > Decimal("0")
        else None
    )
    try:
        inv = prepare_invoice(
            db=db,
            invoice_type=invoice_type,
            client_name=client_name,
            billing_period=billing_period,
            invoice_number=invoice_number,
            po_number=po_number,
            item_description=item_description,
            rate=Decimal(rate),
            qty=Decimal(qty),
            leave_deduction=Decimal(leave_deduction),
            total_amount=Decimal(total_amount),
            currency=currency,
            template_path=Path(tpl.file_path),
            bill_to_address=effective_bill_to,
            leave_description=leave_desc,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    person = db.query(Person).filter(Person.canonical_name == rec.name).first()
    if not person:
        person = Person(canonical_name=rec.name)
        db.add(person)
        db.flush()
    db.add(
        InvoiceLineCalculation(
            invoice_id=inv.id,
            person_id=person.id,
            inputs_json={"billing_period": billing_period, "rate": str(eff_rate), "leave_deduction": str(eff_leave)},
            computed_amount=eff_final,
            description=item_desc,
        )
    )
    db.commit()

    return {"id": inv.id, "invoice_number": inv.invoice_number, "status": inv.status, "pdf_path": inv.pdf_path}


@app.get("/api/invoices")
def list_invoices(db: Session = Depends(get_db)):
    invs = db.query(Invoice).order_by(Invoice.id.desc()).all()
    clients = {c.id: c.name for c in db.query(Client).all()}
    return [
        {
            "id": i.id,
            "invoice_number": i.invoice_number,
            "client": clients.get(i.client_id, str(i.client_id)),
            "billing_period": i.billing_month.strftime("%Y-%m"),
            "status": i.status,
            "currency": i.currency,
            "total_amount": str(i.total_amount),
            "pdf_path": i.pdf_path,
            "approved_at": i.approved_at.isoformat() if i.approved_at else None,
        }
        for i in invs
    ]


@app.post("/api/invoices/{invoice_id}/approve")
def approve_invoice_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv.status in ("approved", "sent"):
        raise HTTPException(status_code=400, detail=f"Invoice {inv.invoice_number} is already {inv.status}")
    lines = db.query(InvoiceLineCalculation).filter(InvoiceLineCalculation.invoice_id == inv.id).count()
    if lines > 0:
        res = generate_invoice_pack(db, invoice_id)
        if not res["created"]:
            raise HTTPException(status_code=400, detail="; ".join(res["missing"]))
        inv.pdf_path = str(res["pack_path"])
        db.commit()
    try:
        inv = approve_invoice(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": inv.id, "status": inv.status, "approved_at": inv.approved_at.isoformat() if inv.approved_at else None}


@app.post("/api/invoices/{invoice_id}/finalize")
def finalize_invoice_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    try:
        inv = finalize_invoice(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": inv.id, "status": inv.status}


@app.get("/api/invoices/{invoice_id}/pdf")
def download_invoice_pdf(
    invoice_id: int,
    download: bool = Query(False),
    db: Session = Depends(get_db),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    # Approved invoices are frozen; serve their saved combined PDF unchanged
    if inv.status == "approved" and inv.pdf_path and Path(inv.pdf_path).exists():
        p = Path(inv.pdf_path)
        return FileResponse(p, filename=p.name if download else None, media_type="application/pdf")

    try:
        res = generate_invoice_pack(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not res["created"] or not res["pack_path"]:
        inv.status = "draft"
        db.commit()
        raise HTTPException(status_code=400, detail="; ".join(res["missing"]))

    pack_path = Path(res["pack_path"])
    inv.pdf_path = str(pack_path)
    db.commit()
    if download:
        return FileResponse(pack_path, filename=pack_path.name, media_type="application/pdf")
    return FileResponse(pack_path, media_type="application/pdf")


@app.post("/api/assistant/chat")
def assistant_chat_endpoint(
    message: str = Query(...),
    confirm: bool = Query(False),
    db: Session = Depends(get_db),
):
    return run_assistant_chat(db, message=message, confirm=confirm)


@app.post("/api/invoices/{invoice_id}/reject")
def reject_invoice_endpoint(
    invoice_id: int,
    reason: str = Query(...),
    db: Session = Depends(get_db),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv.status = "rejected"
    db.commit()
    return {"id": inv.id, "status": inv.status, "reason": reason}


@app.get("/api/invoices/{invoice_id}/email-preview")
def email_preview_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    try:
        return build_email_preview(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/invoices/{invoice_id}/send")
def send_invoice_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    try:
        return send_invoice_email(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/invoices/{invoice_id}")
def delete_invoice_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    db.delete(inv)
    db.commit()
    return {"deleted": invoice_id}


@app.post("/api/invoices/{invoice_id}/pack")
def build_invoice_pack_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    try:
        res = generate_invoice_pack(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not res["created"]:
        raise HTTPException(status_code=400, detail="; ".join(res["missing"]))
    return res


@app.get("/api/invoices/{invoice_id}/pack")
def get_invoice_pack_endpoint(
    invoice_id: int,
    download: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        res = generate_invoice_pack(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not res["created"] or not res["pack_path"]:
        raise HTTPException(status_code=400, detail="; ".join(res["missing"]))
    pack_path = Path(res["pack_path"])
    if download:
        return FileResponse(pack_path, filename=pack_path.name, media_type="application/pdf")
    return FileResponse(pack_path, media_type="application/pdf")


@app.post("/api/assistant/chat")
def assistant_chat_endpoint(
    message: str = Query(...),
    confirm: bool = Query(False),
    db: Session = Depends(get_db),
):
    return run_assistant_chat(db, message=message, confirm=confirm)


@app.post("/api/invoices/{invoice_id}/reject")
def reject_invoice_endpoint(
    invoice_id: int,
    reason: str = Query(...),
    db: Session = Depends(get_db),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv.status = "rejected"
    db.commit()
    return {"id": inv.id, "status": inv.status, "reason": reason}


@app.get("/api/invoices/{invoice_id}/email-preview")
def email_preview_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    try:
        return build_email_preview(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/invoices/{invoice_id}/send")
def send_invoice_endpoint(invoice_id: int, db: Session = Depends(get_db)):
    try:
        return send_invoice_email(db, invoice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
