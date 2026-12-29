from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
from typing import Any, Optional

import openpyxl
from sqlalchemy.orm import Session

from .ingestion import get_data_dir
from .models import AuditLog, Client, Invoice

# Exact cell mappings from Invoice_Final4/config.py
TEMPLATE_CELL_MAPS: dict[str, dict[str, Any]] = {
    "HPH": {
        "sheet": "HPH",
        "bill_name": "B9",
        "bill_address": "B10",
        "date": "H9",
        "inv": "I9",
        "po_no": "I10",
        "period": "B18",
        "item": "B20",
        "qty": "G20",
        "rate": "H20",
        "amount": "I20",
        "leave_text": "B22",
        "leave_amt": "I22",
        "total": "I36",
    },
    "ASW": {
        "sheet": "AS Watson",
        "bill_name": "B10",
        "bill_address": "B11",
        "date": "H10",
        "inv": "I10",
        "po_no": "I11",
        "period": "B19",
        "item": "B21",
        "qty": "G21",
        "rate": "H21",
        "amount": "I21",
        "leave_text": "B23",
        "leave_amt": "I23",
        "total": "I42",
    },
    "DFI": {
        "sheet": "DFI",
        "bill_name": "B10",
        "date": "H10",
        "inv": "I10",
        "po_no": "I11",
        "period": "B18",
        "item": "B20",
        "qty": "G20",
        "rate": "H20",
        "amount": "I20",
        "leave_text": None,
        "leave_amt": None,
        "total": "I37",
    },
}


def export_excel_to_pdf(xlsx_path: Path, pdf_path: Path) -> bool:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    # 1. Try Microsoft Excel COM (same as 2_main.py)
    try:
        import win32com.client  # type: ignore

        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        try:
            wb = excel.Workbooks.Open(str(xlsx_path.resolve()))
            wb.ExportAsFixedFormat(0, str(pdf_path.resolve()))
            wb.Close(False)
            return pdf_path.exists()
        finally:
            excel.Quit()
    except Exception:
        pass

    # 2. Fallback: LibreOffice headless
    try:
        subprocess.run(
            ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(pdf_path.parent), str(xlsx_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return pdf_path.exists()
    except Exception:
        return False


def prepare_invoice(
    db: Session,
    invoice_type: str,
    client_name: str,
    billing_period: str,
    invoice_number: str,
    po_number: Optional[str],
    item_description: str,
    rate: Decimal,
    qty: Decimal,
    leave_deduction: Decimal,
    total_amount: Decimal,
    currency: str,
    template_path: Path,
    invoice_date: Optional[date] = None,
    bill_to_address: Optional[str] = None,
    leave_description: Optional[str] = None,
) -> Invoice:
    ttype = invoice_type.upper()
    if ttype not in TEMPLATE_CELL_MAPS:
        raise ValueError(f"Unsupported invoice_type: {invoice_type!r}")
    if not template_path.exists():
        raise FileNotFoundError(f"Template not found: {template_path}")

    existing_inv = db.query(Invoice).filter(Invoice.invoice_number == invoice_number).first()
    if existing_inv:
        raise ValueError(f"Duplicate invoice number: {invoice_number!r}")

    inv_date = invoice_date or date.today()
    out_dir = get_data_dir() / "generated_invoices" / billing_period
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_inv = invoice_number.replace("/", "-").replace("\\", "-")
    working_xlsx = out_dir / f"{safe_inv}{template_path.suffix}"
    pdf_path = out_dir / f"{safe_inv}.pdf"

    shutil.copy2(template_path, working_xlsx)
    keep_vba = template_path.suffix.lower() == ".xlsm"
    wb = openpyxl.load_workbook(working_xlsx, keep_vba=keep_vba)
    cmap = TEMPLATE_CELL_MAPS[ttype]
    ws = wb[cmap["sheet"]] if cmap["sheet"] in wb.sheetnames else wb.active

    ws[cmap["bill_name"]] = client_name
    if bill_to_address and bill_to_address.strip():
        addr_cell = cmap.get("bill_address")
        if addr_cell:
            ws[addr_cell] = bill_to_address.strip()
            from copy import copy
            al = copy(ws[addr_cell].alignment)
            al.wrap_text = True
            ws[addr_cell].alignment = al
    ws[cmap["date"]] = inv_date.strftime("%d-%b-%Y")
    ws[cmap["inv"]] = invoice_number
    if po_number:
        ws[cmap["po_no"]] = po_number
    ws[cmap["period"]] = f"Billing period: {billing_period}"
    ws[cmap["item"]] = item_description
    from copy import copy as _copy_align
    _item_al = _copy_align(ws[cmap["item"]].alignment)
    _item_al.wrap_text = True
    ws[cmap["item"]].alignment = _item_al
    ws.row_dimensions[ws[cmap["item"]].row].height = 54
    ws[cmap["qty"]] = float(qty)
    ws[cmap["rate"]] = float(rate)
    ws[cmap["amount"]] = float((rate * qty).quantize(Decimal("0.01")))
    if cmap["leave_text"] and leave_deduction > Decimal("0"):
        ws[cmap["leave_text"]] = leave_description or "Less: Unpaid leave deduction"
        ws[cmap["leave_amt"]] = float(-leave_deduction)
    ws[cmap["total"]] = float(total_amount)
    wb.save(working_xlsx)
    wb.close()

    export_excel_to_pdf(working_xlsx, pdf_path)

    client = db.query(Client).filter(Client.name == client_name).first()
    if not client:
        client = Client(name=client_name, default_currency=currency)
        db.add(client)
        db.flush()

    inv = Invoice(
        invoice_number=invoice_number,
        client_id=client.id,
        billing_month=date.fromisoformat(f"{billing_period}-01"),
        status="prepared",
        currency=currency,
        total_amount=total_amount,
        pdf_path=str(pdf_path) if pdf_path.exists() else str(working_xlsx),
    )
    db.add(inv)
    db.flush()
    db.add(
        AuditLog(
            action="prepare_invoice",
            entity_type="invoice",
            entity_id=str(inv.id),
            after_json={"invoice_number": invoice_number, "status": "prepared", "total": str(total_amount)},
        )
    )
    db.commit()
    db.refresh(inv)
    return inv


def approve_invoice(db: Session, invoice_id: int, approved_by: Optional[int] = None) -> Invoice:
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise ValueError("Invoice not found")
    if inv.status not in ("draft", "prepared"):
        raise ValueError(f"Cannot approve invoice in status {inv.status!r}")
    inv.status = "approved"
    inv.approved_by = approved_by
    inv.approved_at = datetime.utcnow()
    db.add(AuditLog(user_id=approved_by, action="approve_invoice", entity_type="invoice", entity_id=str(inv.id)))
    db.commit()
    db.refresh(inv)
    return inv


def finalize_invoice(db: Session, invoice_id: int) -> Invoice:
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise ValueError("Invoice not found")
    if inv.status != "approved":
        raise ValueError("Invoice must be approved before finalizing")
    inv.status = "finalized"
    db.add(AuditLog(action="finalize_invoice", entity_type="invoice", entity_id=str(inv.id)))
    db.commit()
    db.refresh(inv)
    return inv
