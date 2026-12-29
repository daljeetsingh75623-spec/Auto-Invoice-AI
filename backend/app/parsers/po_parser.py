from pathlib import Path
import re
from typing import Any, Optional

import openpyxl
from pypdf import PdfReader

from .base import ParseIssue, ParseResult, SourceReference, parse_date, parse_decimal

PO_HEADER_ALIASES = {
    "po_number": ["po number", "po no", "po #", "purchase order"],
    "client": ["client", "company", "customer"],
    "emp_id": ["emp id", "employee id"],
    "name": ["name", "employee name", "resource name"],
    "start_date": ["start date", "valid from", "effective from"],
    "expiry_date": ["expiry date", "end date", "valid to", "valid until"],
    "total_amount": ["po amount", "total amount", "amount", "value"],
    "rate": ["rate", "bill rate", "unit price"],
    "currency": ["currency", "curr"],
}


def _parse_po_excel(path: Path) -> ParseResult:
    result = ParseResult()
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:
        result.errors.append(ParseIssue("invalid_workbook", f"Cannot open PO Excel: {exc}", "error", SourceReference(path.name)))
        return result

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        if ws.sheet_state != "visible":
            continue

        header_row_idx = None
        col_map: dict[str, int] = {}
        for r_idx in range(1, min(15, ws.max_row + 1)):
            vals = [str(c.value or "").strip().lower() for c in ws[r_idx]]
            candidate: dict[str, int] = {}
            for field, aliases in PO_HEADER_ALIASES.items():
                for alias in aliases:
                    if alias in vals:
                        candidate[field] = vals.index(alias)
                        break
            if "po_number" in candidate:
                header_row_idx = r_idx
                col_map = candidate
                break

        if header_row_idx is None:
            result.errors.append(ParseIssue("missing_headers", "Could not locate PO Number header", "error", SourceReference(path.name, sheet_name)))
            continue

        grouped: dict[str, dict[str, Any]] = {}
        for r_idx, r in enumerate(ws.iter_rows(min_row=header_row_idx + 1, values_only=True), start=header_row_idx + 1):
            if all(v is None or str(v).strip() == "" for v in r):
                continue
            src = SourceReference(path.name, sheet_name, r_idx)

            def get_val(field: str) -> Any:
                idx = col_map.get(field)
                return r[idx] if idx is not None and idx < len(r) else None

            po_num = str(get_val("po_number") or "").strip()
            if not po_num:
                result.errors.append(ParseIssue("missing_po_number", "Row missing PO number", "error", src))
                continue

            if po_num not in grouped:
                grouped[po_num] = {
                    "po_number": po_num,
                    "client": str(get_val("client") or "").strip() or None,
                    "start_date": parse_date(get_val("start_date")),
                    "expiry_date": parse_date(get_val("expiry_date")),
                    "total_amount": parse_decimal(get_val("total_amount")),
                    "currency": (str(get_val("currency") or "HKD").strip().upper()),
                    "employees": [],
                    "source": src,
                }
                if grouped[po_num]["expiry_date"] is None:
                    result.warnings.append(ParseIssue("missing_po_expiry", f"PO {po_num} missing expiry date", "warning", src))

            emp_name = str(get_val("name") or "").strip() or None
            emp_id = str(get_val("emp_id") or "").strip() or None
            rate = parse_decimal(get_val("rate"))
            if emp_name or emp_id:
                grouped[po_num]["employees"].append({
                    "emp_id": emp_id,
                    "name": emp_name,
                    "rate": rate,
                    "source": src,
                })

        result.records.extend(grouped.values())

    return result


def _parse_po_pdf(path: Path) -> ParseResult:
    result = ParseResult()
    try:
        reader = PdfReader(str(path))
        full_text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as exc:
        result.errors.append(ParseIssue("invalid_pdf", f"Cannot read PO PDF: {exc}", "error", SourceReference(path.name)))
        return result

    src = SourceReference(path.name, "page 1", 1)
    po_match = re.search(r"PO\s*(?:No\.?|Number|#)?\s*[:\-]?\s*([A-Za-z0-9\-_/]+)", full_text, re.IGNORECASE)
    amt_match = re.search(r"(HKD|USD)\s*([0-9,]+(?:\.[0-9]{1,4})?)", full_text, re.IGNORECASE)
    emp_matches = re.findall(r"(?:Resource|Employee)\s*[:\-]\s*([A-Za-z][A-Za-z\s\.]+)", full_text, re.IGNORECASE)

    po_num = po_match.group(1).strip() if po_match else None
    addr_match = re.search(r"(?:bill\s*to|client\s*address|client|address)\s*[:\-]\s*(.+?)(?:\n\s*\n|project\s*:|po\s*(?:no|number|#)|date\s*:|$)", full_text, re.I | re.S)
    bill_to_addr = "\n".join(line.strip() for line in addr_match.group(1).splitlines() if line.strip()) if addr_match else None
    skill_match = re.search(r"(?:skill\s*set.*?)\n+\s*1\.?\s*\n+\s*(?:\d+\s+)?([A-Za-z][A-Za-z0-9 /&\-]+?)\s*\n+\s*[\d,]+", full_text, re.I | re.S)
    skill_set = " ".join(skill_match.group(1).split()) if skill_match else None
    if skill_set and " - " in skill_set:
        skill_set = skill_set.split(" - ", 1)[0].strip()

    if not po_num and not bill_to_addr:
        result.errors.append(ParseIssue("missing_po_number", "Could not extract PO number from PDF", "error", src))
        return result

    currency = amt_match.group(1).upper() if amt_match else "HKD"
    total_amount = parse_decimal(amt_match.group(2)) if amt_match else None
    if total_amount is None:
        result.warnings.append(ParseIssue("missing_po_amount", f"Could not extract PO amount for {po_num}", "warning", src))

    employees = [{"emp_id": None, "name": e.strip(), "rate": None, "source": src} for e in emp_matches]
    if not employees:
        result.warnings.append(ParseIssue("missing_po_employees", f"No employee names extracted for PO {po_num}", "warning", src))

    result.records.append({
        "po_number": po_num,
        "client": None,
        "bill_to_address": bill_to_addr,
        "skill_set": skill_set,
        "start_date": None,
        "expiry_date": None,
        "total_amount": total_amount,
        "currency": currency,
        "employees": employees,
        "source": src,
    })
    return result


def parse_po(path: Path) -> ParseResult:
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        return _parse_po_excel(path)
    if ext == ".pdf":
        return _parse_po_pdf(path)
    return ParseResult(
        errors=[
            ParseIssue(
                code="unsupported_format",
                message=f"Unsupported PO format: {ext!r}",
                severity="error",
                source=SourceReference(filename=path.name),
            )
        ]
    )
