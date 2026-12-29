import hashlib
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

import openpyxl
from sqlalchemy.orm import Session

from .models import (
    BillingStatusImport,
    BillingStatusRow,
    Client,
    IngestedFile,
    Person,
    PersonAlias,
)

HEADER_ALIASES = {
    "emp_id": ["emp id", "emp_id", "employee id"],
    "name": ["name of resource", "resource name", "name"],
    "bill_rate": ["bill rate", "rate"],
    "invoice_number": ["invoicing status", "invoice no", "invoice no.", "invoice number"],
    "raw_instruction_text": ["instructions by client", "instruction by client", "instructions"],
    "actual_invoicing": ["actual invoicing", "actual invoice", "actual amount"],
    "comments": ["comments", "comment", "remarks"],
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_money(val: Any) -> tuple[Optional[Decimal], str]:
    if val is None or str(val).strip() in ("", "-", "N/A"):
        return None, "HKD"
    s = str(val).strip()
    currency = "USD" if "USD" in s.upper() else "HKD"
    cleaned = re.sub(r"[^0-9.-]", "", s)
    if not cleaned or cleaned in ("-", "."):
        return None, currency
    try:
        return Decimal(cleaned), currency
    except InvalidOperation:
        return None, currency


def _find_header_row(ws) -> tuple[int, dict[str, int]]:
    for row_idx in range(1, min(10, ws.max_row + 1)):
        row_vals = [str(c.value or "").strip().lower() for c in ws[row_idx]]
        col_map: dict[str, int] = {}
        for field, aliases in HEADER_ALIASES.items():
            for alias in aliases:
                if alias in row_vals:
                    col_map[field] = row_vals.index(alias)
                    break
        if "name" in col_map:
            return row_idx, col_map
    return 2, {}


def _get_or_create_client(db: Session, name: str) -> Client:
    client = db.query(Client).filter(Client.name == name).first()
    if not client:
        client = Client(name=name)
        db.add(client)
        db.flush()
    return client


def _match_person(db: Session, name: str, emp_id: Optional[str]) -> Optional[Person]:
    if emp_id:
        p = db.query(Person).filter(Person.employee_id == emp_id).first()
        if p:
            return p
    p = db.query(Person).filter(Person.canonical_name == name).first()
    if p:
        return p
    alias = db.query(PersonAlias).filter(PersonAlias.alias_name == name).first()
    if alias:
        return db.query(Person).filter(Person.id == alias.person_id).first()
    return None


def import_workbook(
    db: Session,
    xlsx_path: Path,
    sheets: Optional[list[str]] = None,
    billing_month: Optional[date] = None,
) -> dict[str, Any]:
    file_hash = _sha256_file(xlsx_path)
    ingested = db.query(IngestedFile).filter(IngestedFile.sha256_hash == file_hash).first()
    if not ingested:
        ingested = IngestedFile(
            source_type="mailbox_b",
            filename=xlsx_path.name,
            sha256_hash=file_hash,
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            storage_path=str(xlsx_path),
            status="imported",
        )
        db.add(ingested)
        db.flush()

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    target_sheets = sheets or [s for s in wb.sheetnames if wb[s].sheet_state == "visible"]

    results: dict[str, Any] = {"file": xlsx_path.name, "sheets": {}}

    for sheet_name in target_sheets:
        if sheet_name not in wb.sheetnames:
            results["sheets"][sheet_name] = {"error": "Sheet not found"}
            continue

        ws = wb[sheet_name]
        header_row_idx, col_map = _find_header_row(ws)
        errors: list[dict[str, Any]] = []
        if not col_map:
            errors.append({"row": header_row_idx, "code": "missing_headers", "message": "Could not locate 'Name of Resource' header"})
            results["sheets"][sheet_name] = {"rows_imported": 0, "by_client": {}, "errors": errors}
            continue

        imp = BillingStatusImport(
            ingested_file_id=ingested.id,
            sheet_name=sheet_name,
            billing_month=billing_month,
        )
        db.add(imp)
        db.flush()

        current_client = "A.S. WATSON"
        by_client: Counter[str] = Counter()
        seen_invoices: defaultdict[str, list[tuple[int, str]]] = defaultdict(list)
        rows_imported = 0
        carry_both_note: Optional[str] = None

        for r_idx, r in enumerate(ws.iter_rows(min_row=header_row_idx + 1, values_only=True), start=header_row_idx + 1):
            if all(v is None or str(v).strip() == "" for v in r):
                continue

            name_idx = col_map["name"]
            raw_name = str(r[name_idx]).strip() if name_idx < len(r) and r[name_idx] is not None else ""
            col_a = str(r[0]).strip() if len(r) > 0 and r[0] is not None else ""

            if col_a and not raw_name:
                current_client = col_a
                carry_both_note = None
                continue
            if not raw_name:
                continue

            def get_val(field: str) -> Any:
                idx = col_map.get(field)
                return r[idx] if idx is not None and idx < len(r) else None

            raw_emp_id = str(get_val("emp_id") or "").strip() or None
            bill_rate, currency = _parse_money(get_val("bill_rate"))
            actual_invoicing, _ = _parse_money(get_val("actual_invoicing"))
            invoice_no = str(get_val("invoice_number") or "").strip() or None
            instruction = " ".join(str(get_val("raw_instruction_text") or "").split()) or None
            if not instruction and carry_both_note:
                instruction = carry_both_note
            carry_both_note = instruction if (instruction and "both" in instruction.lower()) else None
            comments = " ".join(str(get_val("comments") or "").split()) or None

            if not raw_emp_id:
                errors.append({"row": r_idx, "client": current_client, "name": raw_name, "code": "missing_emp_id", "message": "Missing Emp ID"})

            if bill_rate is None:
                errors.append({"row": r_idx, "client": current_client, "name": raw_name, "code": "missing_bill_rate", "message": "Missing or unparseable bill rate"})

            if not invoice_no or invoice_no == "-":
                instr_lower = (instruction or "").lower()
                if "advance" not in instr_lower and "received" not in instr_lower and "no invoice" not in instr_lower and "both" not in instr_lower:
                    errors.append({"row": r_idx, "client": current_client, "name": raw_name, "code": "unexplained_no_invoice", "message": "No invoice number and no explanation in instructions"})
            else:
                norm_inv = re.sub(r"[-_/\s]+", "", invoice_no).upper()
                seen_invoices[norm_inv].append((r_idx, invoice_no))

            client = _get_or_create_client(db, current_client)
            person = _match_person(db, raw_name, raw_emp_id)

            row_obj = BillingStatusRow(
                import_id=imp.id,
                client_id=client.id,
                person_id=person.id if person else None,
                raw_name=raw_name,
                raw_employee_id=raw_emp_id,
                bill_rate=bill_rate,
                currency=currency,
                invoice_number=invoice_no,
                raw_instruction_text=instruction,
                actual_invoicing=actual_invoicing,
                comments=comments,
                raw_row_json={str(k): (str(v) if v is not None else None) for k, v in enumerate(r)},
            )
            db.add(row_obj)
            by_client[current_client] += 1
            rows_imported += 1

        for norm_inv, entries in seen_invoices.items():
            if len(entries) > 1:
                row_nums = [e[0] for e in entries]
                raw_nums = [e[1] for e in entries]
                errors.append({
                    "row": row_nums,
                    "code": "possible_shared_invoice",
                    "normalized_invoice_number": norm_inv,
                    "invoice_numbers": raw_nums,
                    "message": f"Possible shared invoice '{norm_inv}' ({raw_nums}) appears on rows {row_nums}",
                })

        imp.error_report_json = {"errors": errors, "by_client": dict(by_client)}
        results["sheets"][sheet_name] = {
            "rows_imported": rows_imported,
            "by_client": dict(by_client),
            "errors": errors,
        }

    db.commit()
    return results
