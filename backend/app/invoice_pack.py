import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Any, Optional

from pypdf import PdfReader, PdfWriter
from sqlalchemy.orm import Session

from .ingestion import get_data_dir
from .models import (
    Client,
    IngestedFile,
    Invoice,
    InvoiceLineCalculation,
    PODocument,
    POPersonLink,
    Timesheet,
)

UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"}
EXCEL_EXTS = {".xlsx", ".xlsm", ".xls"}


def sanitize_pack_filename(invoice_number: str, client_name: str, billing_period: str) -> str:
    raw = f"{invoice_number}_{client_name}_{billing_period}"
    safe = UNSAFE_FILENAME_RE.sub("_", raw).strip("_")
    return f"{safe}.pdf"


def _convert_excel_to_pdf(src: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("LibreOffice (soffice) is required to convert Excel sources to PDF")
    subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(src)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    pdf_path = out_dir / f"{src.stem}.pdf"
    if not pdf_path.exists():
        raise FileNotFoundError(f"LibreOffice did not produce {pdf_path}")
    return pdf_path


def _convert_image_to_pdf(src: Path, out_dir: Path) -> Path:
    from PIL import Image

    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / f"{src.stem}.pdf"
    with Image.open(src) as img:
        rgb = img.convert("RGB")
        rgb.save(pdf_path, "PDF")
    return pdf_path


def _ensure_pdf(src: Path, scratch_dir: Path) -> Path:
    ext = src.suffix.lower()
    if ext == ".pdf":
        return src
    if ext in EXCEL_EXTS:
        return _convert_excel_to_pdf(src, scratch_dir)
    if ext in IMAGE_EXTS:
        return _convert_image_to_pdf(src, scratch_dir)
    raise ValueError(f"Unsupported source format for invoice pack: {src.suffix}")


def _is_po_valid_for_month(po: PODocument, billing_month: date) -> bool:
    if po.start_date and billing_month < po.start_date.replace(day=1):
        return False
    if po.expiry_date and billing_month > po.expiry_date.replace(day=1):
        return False
    return True


def generate_invoice_pack(
    db: Session,
    invoice_id: int,
    output_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Build a merged PDF pack for an invoice: invoice PDF, then each line's timesheet and PO."""
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")
    if not inv.pdf_path or not Path(inv.pdf_path).exists():
        raise ValueError(f"Generated invoice PDF not found for invoice {inv.invoice_number}")

    client = db.query(Client).filter(Client.id == inv.client_id).first()
    client_name = client.name if client else "Unknown"
    billing_month = inv.billing_month
    billing_period = billing_month.strftime("%Y-%m")

    pack_dir = output_dir or (get_data_dir() / "invoice_packs" / billing_period)
    pack_dir.mkdir(parents=True, exist_ok=True)
    pack_filename = sanitize_pack_filename(inv.invoice_number, client_name, billing_period)
    pack_path = pack_dir / pack_filename

    if inv.status == "approved" and pack_path.exists():
        raise ValueError(f"Cannot overwrite approved invoice pack: {pack_path.name}")

    lines = (
        db.query(InvoiceLineCalculation)
        .filter(InvoiceLineCalculation.invoice_id == inv.id)
        .order_by(InvoiceLineCalculation.id.asc())
        .all()
    )
    if not lines:
        raise ValueError(f"Invoice {inv.invoice_number} has no line items")

    safe_inv = inv.invoice_number.replace("/", "-").replace("\\", "-")
    base_inv_pdf = get_data_dir() / "generated_invoices" / billing_period / f"{safe_inv}.pdf"
    if not base_inv_pdf.exists():
        base_inv_pdf = Path(inv.pdf_path)

    missing: list[str] = []
    source_pdfs: list[Path] = [base_inv_pdf]
    scratch_dir = pack_dir / "_converted"
    seen_po_ids: set[int] = set()

    for line in lines:
        pid = line.person_id
        # 1. Timesheet matched by person_id + billing_month
        ts = (
            db.query(Timesheet)
            .filter(
                Timesheet.person_id == pid,
                Timesheet.billing_month == billing_month,
            )
            .order_by(Timesheet.id.desc())
            .first()
        )
        ts_file = (
            db.query(IngestedFile).filter(IngestedFile.id == ts.ingested_file_id).first()
            if ts and ts.ingested_file_id
            else None
        )
        if not ts or not ts_file or not ts_file.storage_path or not Path(ts_file.storage_path).exists():
            missing.append(f"Missing timesheet for person_id={pid} ({billing_period})")
        elif ts_file.status in ("unmatched", "pending", "error"):
            missing.append(f"Unconfirmed timesheet match for person_id={pid} (status={ts_file.status})")
        else:
            source_pdfs.append(_ensure_pdf(Path(ts_file.storage_path), scratch_dir))

        # 2. PO matched by person_id + client_id + valid for billing_month
        po_links = db.query(POPersonLink).filter(POPersonLink.person_id == pid).all()
        valid_po: Optional[PODocument] = None
        expired_found = False
        for link in po_links:
            po = (
                db.query(PODocument)
                .filter(PODocument.id == link.po_document_id, PODocument.client_id == inv.client_id)
                .first()
            )
            if not po:
                continue
            if not _is_po_valid_for_month(po, billing_month):
                expired_found = True
                continue
            valid_po = po
            break

        po_file = (
            db.query(IngestedFile).filter(IngestedFile.id == valid_po.ingested_file_id).first()
            if valid_po and valid_po.ingested_file_id
            else None
        )
        if not valid_po:
            if expired_found:
                missing.append(f"Expired PO for person_id={pid} ({billing_period})")
            else:
                missing.append(f"Missing PO for person_id={pid} (client_id={inv.client_id})")
        elif not po_file or not po_file.storage_path or not Path(po_file.storage_path).exists():
            missing.append(f"PO file missing on disk for person_id={pid} (po_id={valid_po.id})")
        elif po_file.status in ("unmatched", "pending", "error"):
            missing.append(f"Unconfirmed PO match for person_id={pid} (status={po_file.status})")
        elif valid_po.id not in seen_po_ids:
            seen_po_ids.add(valid_po.id)
            source_pdfs.append(_ensure_pdf(Path(po_file.storage_path), scratch_dir))

    if missing:
        return {
            "created": False,
            "invoice_id": inv.id,
            "invoice_number": inv.invoice_number,
            "missing": missing,
            "pack_path": None,
        }

    writer = PdfWriter()
    for pdf_file in source_pdfs:
        reader = PdfReader(str(pdf_file))
        for page in reader.pages:
            writer.add_page(page)

    with pack_path.open("wb") as f:
        writer.write(f)

    return {
        "created": True,
        "invoice_id": inv.id,
        "invoice_number": inv.invoice_number,
        "missing": [],
        "pack_path": str(pack_path),
        "filename": pack_filename,
        "page_count": len(writer.pages),
    }
