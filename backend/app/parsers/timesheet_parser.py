import re
from pathlib import Path
from typing import Any, Optional

import openpyxl
from pypdf import PdfReader

from .base import ParseIssue, ParseResult, SourceReference, parse_date, parse_decimal

TS_HEADER_ALIASES = {
    "emp_id": ["emp id", "emp_id", "employee id"],
    "name": ["name", "employee name", "resource name", "name of resource"],
    "date": ["date", "work date", "attendance date"],
    "working_days": ["working days", "days worked", "days"],
    "working_hours": ["working hours", "hours worked", "hours"],
    "leave_days": ["leave days", "leave", "days off"],
    "leave_category": ["leave category", "leave type", "paid/unpaid"],
    "leave_subcategory": ["leave subcategory", "leave reason", "subcategory"],
}

PAID_KEYWORDS = {"paid", "annual", "medical", "casual", "maternity", "paternity"}
UNPAID_KEYWORDS = {"unpaid", "lwp", "leave without pay", "loss of pay", "lop", "absent", "sick"}


def _classify_leave(category: Optional[str], subcategory: Optional[str]) -> str:
    combined = f"{category or ''} {subcategory or ''}".strip().lower()
    if not combined:
        return "none"
    if any(k in combined for k in UNPAID_KEYWORDS):
        return "unpaid"
    if any(k in combined for k in PAID_KEYWORDS):
        return "paid"
    return "unknown"


def _parse_pdf_timesheet(path: Path) -> ParseResult:
    result = ParseResult()
    try:
        reader = PdfReader(str(path))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as exc:
        result.errors.append(
            ParseIssue(
                code="invalid_pdf",
                message=f"Cannot open timesheet PDF: {exc}",
                severity="error",
                source=SourceReference(filename=path.name),
            )
        )
        return result

    days_match = re.search(r"(?:working\s*days|total\s*days|days\s*worked|payable\s*days)\s*[:\-]?\s*(\d+(?:\.\d+)?)", text, re.I)
    hours_match = re.search(r"(?:working\s*hours|total\s*hours|hours\s*worked)\s*[:\-]?\s*(\d+(?:\.\d+)?)", text, re.I)
    lwp_match = re.search(r"leave\s*without\s*pay\s*[:\-]?\s*(\d+(?:\.\d+)?)", text, re.I)
    sick_match = re.search(r"sick\s*leave\s*[:\-]?\s*(\d+(?:\.\d+)?)", text, re.I)
    leave_match = re.search(r"(?:leave\s*days|leaves?)\s*[:\-]?\s*(\d+(?:\.\d+)?)", text, re.I)

    unpaid_days = parse_decimal("0")
    if lwp_match:
        unpaid_days += parse_decimal(lwp_match.group(1))
    if sick_match:
        unpaid_days += parse_decimal(sick_match.group(1))
    if not lwp_match and not sick_match and leave_match:
        unpaid_days = parse_decimal(leave_match.group(1))

    name_guess = path.stem.replace("_", " ").strip()
    result.records.append(
        {
            "emp_id": None,
            "name": name_guess,
            "date": None,
            "working_days": parse_decimal(days_match.group(1)) if days_match else None,
            "working_hours": parse_decimal(hours_match.group(1)) if hours_match else None,
            "leave_days": unpaid_days,
            "leave_category": "unpaid" if unpaid_days > 0 else None,
            "leave_subcategory": "sick" if sick_match and parse_decimal(sick_match.group(1)) > 0 else None,
            "leave_type": "unpaid" if unpaid_days > 0 else "none",
            "source_file": path.name,
            "sheet": "pdf",
            "row_number": 1,
        }
    )
    return result


def parse_timesheet(path: Path) -> ParseResult:
    if path.suffix.lower() == ".pdf":
        return _parse_pdf_timesheet(path)
    result = ParseResult()
    if path.suffix.lower() not in (".xlsx", ".xlsm", ".xls"):
        result.errors.append(
            ParseIssue(
                code="unsupported_format",
                message=f"Timesheet parser requires Excel (.xlsx/.xlsm), got {path.suffix!r}",
                severity="error",
                source=SourceReference(filename=path.name),
            )
        )
        return result

    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:
        result.errors.append(
            ParseIssue(
                code="invalid_workbook",
                message=f"Cannot open timesheet workbook: {exc}",
                severity="error",
                source=SourceReference(filename=path.name),
            )
        )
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
            for field, aliases in TS_HEADER_ALIASES.items():
                for alias in aliases:
                    if alias in vals:
                        candidate[field] = vals.index(alias)
                        break
            if "name" in candidate or "emp_id" in candidate:
                header_row_idx = r_idx
                col_map = candidate
                break

        if header_row_idx is None:
            result.errors.append(
                ParseIssue(
                    code="missing_headers",
                    message="Could not locate timesheet header row",
                    severity="error",
                    source=SourceReference(filename=path.name, sheet_or_page=sheet_name),
                )
            )
            continue

        for r_idx, r in enumerate(ws.iter_rows(min_row=header_row_idx + 1, values_only=True), start=header_row_idx + 1):
            if all(v is None or str(v).strip() == "" for v in r):
                continue

            src = SourceReference(filename=path.name, sheet_or_page=sheet_name, row_number=r_idx)

            def get_val(field: str) -> Any:
                idx = col_map.get(field)
                return r[idx] if idx is not None and idx < len(r) else None

            emp_id = str(get_val("emp_id") or "").strip() or None
            name = str(get_val("name") or "").strip() or None
            work_date = parse_date(get_val("date"))
            working_days = parse_decimal(get_val("working_days"))
            working_hours = parse_decimal(get_val("working_hours"))
            leave_days = parse_decimal(get_val("leave_days"))
            raw_cat = str(get_val("leave_category") or "").strip() or None
            raw_sub = str(get_val("leave_subcategory") or "").strip() or None

            if not emp_id and not name:
                result.errors.append(ParseIssue("missing_employee", "Row missing both Emp ID and Name", "error", src))
                continue
            if not emp_id:
                result.warnings.append(ParseIssue("missing_emp_id", f"Missing Emp ID for {name}", "warning", src))

            if working_days is not None and working_days < 0:
                result.errors.append(ParseIssue("invalid_days", "Negative working days", "error", src))
            if working_hours is not None and working_hours < 0:
                result.errors.append(ParseIssue("invalid_hours", "Negative working hours", "error", src))

            leave_class = _classify_leave(raw_cat, raw_sub)
            if (leave_days is not None and leave_days > 0) and leave_class == "unknown":
                result.warnings.append(
                    ParseIssue(
                        code="unknown_leave_category",
                        message=f"Unknown leave category/subcategory: {raw_cat!r} / {raw_sub!r}",
                        severity="warning",
                        source=src,
                    )
                )

            result.records.append({
                "emp_id": emp_id,
                "name": name,
                "date": work_date,
                "working_days": working_days,
                "working_hours": working_hours,
                "leave_days": leave_days,
                "leave_category": leave_class,
                "leave_subcategory": raw_sub,
                "raw_leave_category": raw_cat,
                "source": src,
            })

    return result
