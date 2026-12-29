from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import openpyxl
from sqlalchemy.orm import Session

from .importer import _find_header_row
from .models import EmployeeRecord
from .parsers.billing_status_parser import parse_billing_status


def _format_emp_id(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, float) and val == int(val):
        return str(int(val))
    s = str(val).strip()
    return s if s and s != "-" else None


def sync_employees_from_billing_status(
    db: Session,
    xlsx_path: Path,
    billing_period: str,
    sheets: Optional[list[str]] = None,
) -> dict[str, Any]:
    parsed = parse_billing_status(xlsx_path, sheets=sheets)

    # Also extract Location column per (sheet, row) since it's in the workbook
    loc_map: dict[tuple[str, int], Optional[str]] = {}
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    for sname in (sheets or [s for s in wb.sheetnames if wb[s].sheet_state == "visible"]):
        if sname not in wb.sheetnames:
            continue
        ws = wb[sname]
        h_idx, _ = _find_header_row(ws)
        headers = [str(c.value or "").strip().lower() for c in list(ws.iter_rows(min_row=h_idx, max_row=h_idx))[0]]
        loc_col = next((headers.index(h) for h in ("location",) if h in headers), None)
        if loc_col is not None:
            for r_idx, row in enumerate(ws.iter_rows(min_row=h_idx + 1, values_only=True), start=h_idx + 1):
                if loc_col < len(row) and row[loc_col] is not None:
                    loc_map[(sname, r_idx)] = str(row[loc_col]).strip() or None
    wb.close()

    imported = 0
    updated = 0
    unchanged = 0
    missing_emp_id = 0
    by_client: Counter[str] = Counter()

    for rec in parsed.records:
        src = rec["source"]
        emp_id = _format_emp_id(rec["emp_id"])
        name = rec["name"]
        client = rec["client"]
        inv_ref = rec["invoice_number"]
        if inv_ref == "-":
            inv_ref = None

        if not emp_id:
            missing_emp_id += 1

        by_client[client] += 1
        location = loc_map.get((src.sheet_or_page or "", src.row_number or 0))

        # Match by employee_id + billing_period when available, else (employee_name, client, billing_period)
        existing = None
        if emp_id:
            existing = (
                db.query(EmployeeRecord)
                .filter(
                    EmployeeRecord.employee_id == emp_id,
                    EmployeeRecord.billing_period == billing_period,
                )
                .first()
            )
        else:
            existing = (
                db.query(EmployeeRecord)
                .filter(
                    EmployeeRecord.employee_id.is_(None),
                    EmployeeRecord.employee_name == name,
                    EmployeeRecord.client == client,
                    EmployeeRecord.billing_period == billing_period,
                )
                .first()
            )

        if not existing:
            db.add(
                EmployeeRecord(
                    employee_id=emp_id,
                    employee_name=name,
                    client=client,
                    location=location,
                    billing_rate=rec["bill_rate"],
                    currency=rec["currency"],
                    invoicing_reference=inv_ref,
                    actual_invoicing=rec["actual_invoicing"],
                    client_instructions=rec["raw_instruction_text"],
                    comments=rec["comments"],
                    source_filename=src.filename,
                    source_sheet=src.sheet_or_page or "",
                    source_row=src.row_number or 0,
                    billing_period=billing_period,
                    is_active=True,
                )
            )
            imported += 1
        else:
            changed = False
            updates = {
                "employee_name": name,
                "client": client,
                "location": location,
                "billing_rate": rec["bill_rate"],
                "currency": rec["currency"],
                "invoicing_reference": inv_ref,
                "actual_invoicing": rec["actual_invoicing"],
                "client_instructions": rec["raw_instruction_text"],
                "comments": rec["comments"],
                "source_filename": src.filename,
                "source_sheet": src.sheet_or_page or "",
                "source_row": src.row_number or 0,
            }
            for k, v in updates.items():
                if getattr(existing, k) != v:
                    setattr(existing, k, v)
                    changed = True
            if changed:
                existing.updated_at = datetime.utcnow()
                updated += 1
            else:
                unchanged += 1

    db.commit()
    return {
        "total_rows": len(parsed.records),
        "imported": imported,
        "updated": updated,
        "unchanged": unchanged,
        "missing_emp_id": missing_emp_id,
        "by_client": dict(by_client),
        "warnings": len(parsed.warnings),
        "errors": len(parsed.errors),
    }
