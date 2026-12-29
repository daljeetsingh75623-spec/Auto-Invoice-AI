from decimal import Decimal
from pathlib import Path

import openpyxl
from pypdf import PdfWriter

from backend.app.parsers import parse_billing_status, parse_po, parse_timesheet


def _minimal_pdf_with_text(path: Path, text: str) -> None:
    # Create a valid 1-page PDF with embedded text stream
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    stream = DecodedStreamObject()
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as f:
        writer.write(f)


def test_billing_status_parser_synthetic_and_decimal(tmp_path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Nov'26"
    ws.append([])
    ws.append(["Emp ID", "Name of Resource", "Billing Type", "Bill Rate", "Monthly Unit", "Invoicing Status", "Instructions by Client"])
    ws.append(["E001", "Alice", "monthly", "30,123.4567", 22, "INV-1", "ok"])
    ws.append([None, "Bob", None, None, None, "-", None])

    p = tmp_path / "bs.xlsx"
    wb.save(p)

    res = parse_billing_status(p)
    assert len(res.records) == 2
    assert res.records[0]["bill_rate"] == Decimal("30123.4567")
    assert res.records[0]["billing_type"] == "monthly"
    assert res.records[0]["monthly_unit"] == Decimal("22")
    assert res.records[0]["source"].filename == "bs.xlsx"
    assert res.records[0]["source"].sheet_or_page == "Nov'26"
    assert res.records[0]["source"].row_number == 3

    assert any(e.code == "missing_bill_rate" for e in res.errors)
    assert any(w.code == "missing_emp_id" for w in res.warnings)
    assert any(w.code == "unexplained_no_invoice" for w in res.warnings)


def test_billing_status_parser_real_sample():
    sample = Path("data/Billing status _'2026..xlsx")
    if not sample.exists():
        return
    res = parse_billing_status(sample, sheets=["Nov'26"])
    assert len(res.records) == 35


def test_timesheet_parser_paid_unpaid_unknown_and_errors(tmp_path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Timesheet"
    ws.append(["Emp ID", "Name", "Date", "Working Days", "Working Hours", "Leave Days", "Leave Category", "Leave Subcategory"])
    ws.append(["E001", "Alice", "2026-11-01", 20, 160, 2, "Paid", "Annual Leave"])
    ws.append(["E002", "Bob", "2026-11-01", 19, 152, 3, "Unpaid", "LWP"])
    ws.append(["E003", "Charlie", "2026-11-01", 21, 168, 1, "Special", "Sabbatical"])
    ws.append([None, None, "2026-11-01", -1, -5, 0, None, None])

    p = tmp_path / "ts.xlsx"
    wb.save(p)

    res = parse_timesheet(p)
    assert len(res.records) == 3
    assert res.records[0]["leave_category"] == "paid"
    assert res.records[1]["leave_category"] == "unpaid"
    assert res.records[2]["leave_category"] == "unknown"
    assert any(w.code == "unknown_leave_category" for w in res.warnings)
    assert any(e.code == "missing_employee" for e in res.errors)


def test_po_parser_excel_single_and_multi_employee(tmp_path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "POs"
    ws.append(["PO Number", "Client", "Emp ID", "Name", "Start Date", "Expiry Date", "PO Amount", "Rate", "Currency"])
    ws.append(["PO-100", "ASW", "E001", "Alice", "2026-01-01", "2026-12-31", 500000, 30000, "HKD"])
    ws.append(["PO-200", "HPH", "E002", "Bob", "2026-01-01", "2026-12-31", 900000, 40000, "HKD"])
    ws.append(["PO-200", "HPH", "E003", "Charlie", "2026-01-01", "2026-12-31", 900000, 45000, "HKD"])

    p = tmp_path / "po.xlsx"
    wb.save(p)

    res = parse_po(p)
    assert len(res.records) == 2
    assert len(res.records[0]["employees"]) == 1
    assert len(res.records[1]["employees"]) == 2
    assert res.records[1]["total_amount"] == Decimal("900000")


def test_po_parser_pdf_and_unsupported(tmp_path: Path):
    pdf_path = tmp_path / "po_sample.pdf"
    _minimal_pdf_with_text(pdf_path, "PO Number: PO-PDF-999 HKD 125000.50 Resource: Alice Smith")
    res = parse_po(pdf_path)
    assert len(res.records) == 1
    assert res.records[0]["po_number"] == "PO-PDF-999"
    assert res.records[0]["total_amount"] == Decimal("125000.50")

    bad_path = tmp_path / "bad.txt"
    bad_path.write_text("hello")
    bad_res = parse_po(bad_path)
    assert any(e.code == "unsupported_format" for e in bad_res.errors)
