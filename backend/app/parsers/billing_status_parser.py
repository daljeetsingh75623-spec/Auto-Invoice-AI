from collections import defaultdict
from pathlib import Path
import re
from typing import Any, Optional

import openpyxl

from ..importer import HEADER_ALIASES, _find_header_row, _parse_money
from .base import ParseIssue, ParseResult, SourceReference, parse_decimal

EXTENDED_ALIASES = {
    **HEADER_ALIASES,
    "billing_type": ["billing type", "rate type", "type"],
    "monthly_unit": ["monthly unit", "unit", "working days"],
}


def parse_billing_status(
    path: Path,
    sheets: Optional[list[str]] = None,
) -> ParseResult:
    result = ParseResult()
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:
        result.errors.append(
            ParseIssue(
                code="invalid_workbook",
                message=f"Cannot open Excel workbook: {exc}",
                severity="error",
                source=SourceReference(filename=path.name),
            )
        )
        return result

    target_sheets = sheets or [s for s in wb.sheetnames if wb[s].sheet_state == "visible"]
    for sheet_name in target_sheets:
        if sheet_name not in wb.sheetnames:
            result.errors.append(
                ParseIssue(
                    code="missing_sheet",
                    message=f"Sheet {sheet_name!r} not found",
                    severity="error",
                    source=SourceReference(filename=path.name, sheet_or_page=sheet_name),
                )
            )
            continue

        ws = wb[sheet_name]
        header_row_idx, col_map = _find_header_row(ws)
        # Check optional extended columns on the same header row
        if col_map:
            row_vals = [str(c.value or "").strip().lower() for c in ws[header_row_idx]]
            for field in ("billing_type", "monthly_unit"):
                for alias in EXTENDED_ALIASES[field]:
                    if alias in row_vals:
                        col_map[field] = row_vals.index(alias)
                        break

        if not col_map:
            result.errors.append(
                ParseIssue(
                    code="missing_headers",
                    message="Could not locate 'Name of Resource' header",
                    severity="error",
                    source=SourceReference(filename=path.name, sheet_or_page=sheet_name, row_number=header_row_idx),
                )
            )
            continue

        current_client = "A.S. WATSON"
        carry_both_note: Optional[str] = None
        seen_invoices: defaultdict[str, list[tuple[int, str]]] = defaultdict(list)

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

            src = SourceReference(filename=path.name, sheet_or_page=sheet_name, row_number=r_idx)

            def get_val(field: str) -> Any:
                idx = col_map.get(field)
                return r[idx] if idx is not None and idx < len(r) else None

            emp_id = str(get_val("emp_id") or "").strip() or None
            bill_rate, currency = _parse_money(get_val("bill_rate"))
            actual_invoicing, _ = _parse_money(get_val("actual_invoicing"))
            invoice_no = str(get_val("invoice_number") or "").strip() or None
            instruction = " ".join(str(get_val("raw_instruction_text") or "").split()) or None
            if not instruction and carry_both_note:
                instruction = carry_both_note
            carry_both_note = instruction if (instruction and "both" in instruction.lower()) else None
            comments = " ".join(str(get_val("comments") or "").split()) or None
            billing_type = str(get_val("billing_type") or "").strip().lower() or None
            monthly_unit = parse_decimal(get_val("monthly_unit"))

            if not emp_id:
                result.warnings.append(ParseIssue("missing_emp_id", f"Missing Emp ID for {raw_name}", "warning", src))
            if bill_rate is None:
                result.errors.append(ParseIssue("missing_bill_rate", f"Missing or unparseable bill rate for {raw_name}", "error", src))

            if not invoice_no or invoice_no == "-":
                instr_lower = (instruction or "").lower()
                if not any(k in instr_lower for k in ("advance", "received", "no invoice", "both")):
                    result.warnings.append(
                        ParseIssue("unexplained_no_invoice", f"No invoice number and no explanation for {raw_name}", "warning", src)
                    )
            else:
                norm_inv = re.sub(r"[-_/\s]+", "", invoice_no).upper()
                seen_invoices[norm_inv].append((r_idx, invoice_no))

            result.records.append({
                "client": current_client,
                "emp_id": emp_id,
                "name": raw_name,
                "billing_type": billing_type,
                "bill_rate": bill_rate,
                "currency": currency,
                "monthly_unit": monthly_unit,
                "invoice_number": invoice_no,
                "raw_instruction_text": instruction,
                "actual_invoicing": actual_invoicing,
                "comments": comments,
                "source": src,
            })

        for norm_inv, entries in seen_invoices.items():
            if len(entries) > 1:
                row_nums = [e[0] for e in entries]
                result.warnings.append(
                    ParseIssue(
                        code="possible_shared_invoice",
                        message=f"Possible shared invoice {norm_inv!r} on rows {row_nums}",
                        severity="warning",
                        source=SourceReference(filename=path.name, sheet_or_page=sheet_name, row_number=row_nums[0]),
                    )
                )

    return result
