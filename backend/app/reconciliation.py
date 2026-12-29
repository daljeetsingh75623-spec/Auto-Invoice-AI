from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional


@dataclass
class EmployeeReconciliation:
    emp_id: Optional[str]
    name: str
    client: str
    status: str  # Ready for Invoice | Missing Timesheet | Missing PO | PO Expired | Billing Information Missing | Employee Mismatch | Needs Manual Review
    bill_rate: Optional[Decimal]
    currency: str
    billing_type: Optional[str]
    timesheet_matched: bool = False
    po_matched: bool = False
    po_number: Optional[str] = None
    working_days: Optional[Decimal] = None
    leave_days: Optional[Decimal] = None
    leave_category: Optional[str] = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def reconcile_period(
    billing_records: list[dict[str, Any]],
    timesheet_records: list[dict[str, Any]],
    po_records: list[dict[str, Any]],
    billing_month: date,
) -> list[EmployeeReconciliation]:
    # Index timesheets by emp_id and by normalized name
    ts_by_id: dict[str, list[dict[str, Any]]] = {}
    ts_by_name: dict[str, list[dict[str, Any]]] = {}
    for ts in timesheet_records:
        if ts.get("emp_id"):
            ts_by_id.setdefault(ts["emp_id"].strip(), []).append(ts)
        if ts.get("name"):
            ts_by_name.setdefault(ts["name"].strip().lower(), []).append(ts)

    # Index POs by emp_id and by normalized name (supports 1-to-1 and 1-to-many)
    po_by_id: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    po_by_name: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for po in po_records:
        for emp in po.get("employees", []):
            if emp.get("emp_id"):
                po_by_id.setdefault(emp["emp_id"].strip(), []).append((po, emp))
            if emp.get("name"):
                po_by_name.setdefault(emp["name"].strip().lower(), []).append((po, emp))

    results: list[EmployeeReconciliation] = []

    for b in billing_records:
        emp_id = b.get("emp_id")
        name = b.get("name") or ""
        client = b.get("client") or ""
        bill_rate = b.get("bill_rate")
        currency = b.get("currency") or "HKD"
        billing_type = b.get("billing_type")

        rec = EmployeeReconciliation(
            emp_id=emp_id,
            name=name,
            client=client,
            status="Ready for Invoice",
            bill_rate=bill_rate,
            currency=currency,
            billing_type=billing_type,
        )

        if not emp_id:
            rec.warnings.append("Missing Emp ID in Billing Status; cannot auto-match by ID")

        if bill_rate is None:
            rec.errors.append("Missing bill rate in Billing Status")

        # 1. Match Timesheet
        ts_matches = ts_by_id.get(emp_id, []) if emp_id else []
        if not ts_matches and not emp_id:
            name_matches = ts_by_name.get(name.strip().lower(), [])
            if len(name_matches) > 1:
                rec.errors.append("Ambiguous timesheet match by name alone")
            elif len(name_matches) == 1:
                rec.warnings.append("Timesheet matched by name only (missing Emp ID)")
                ts_matches = name_matches

        if not ts_matches:
            rec.errors.append("Missing timesheet")
        else:
            rec.timesheet_matched = True
            ts = ts_matches[0]
            rec.working_days = ts.get("working_days")
            rec.leave_days = ts.get("leave_days")
            rec.leave_category = ts.get("leave_category")
            if ts.get("leave_category") == "unknown":
                rec.warnings.append("Unknown leave category requires manual review")

        # 2. Match PO
        po_matches = po_by_id.get(emp_id, []) if emp_id else []
        if not po_matches and not emp_id:
            name_po_matches = po_by_name.get(name.strip().lower(), [])
            if len(name_po_matches) > 1:
                rec.errors.append("Ambiguous PO match by name alone")
            elif len(name_po_matches) == 1:
                rec.warnings.append("PO matched by name only (missing Emp ID)")
                po_matches = name_po_matches

        if not po_matches:
            rec.errors.append("Missing PO")
        else:
            rec.po_matched = True
            po, po_emp = po_matches[0]
            rec.po_number = po.get("po_number")

            start_d = po.get("start_date")
            exp_d = po.get("expiry_date")
            if start_d and billing_month < start_d:
                rec.errors.append(f"PO {rec.po_number} not yet valid (starts {start_d})")
            if exp_d and billing_month > exp_d:
                rec.errors.append(f"PO {rec.po_number} expired on {exp_d}")

            if po.get("total_amount") is not None and po["total_amount"] <= Decimal("0"):
                rec.errors.append(f"PO {rec.po_number} has no available amount")

            if po_emp.get("rate") is not None and bill_rate is not None and po_emp["rate"] != bill_rate:
                rec.warnings.append(f"Rate mismatch: Billing Status={bill_rate}, PO={po_emp['rate']}")

            if po.get("client") and client and po["client"].strip().lower() != client.strip().lower():
                rec.warnings.append(f"Client mismatch: Billing Status={client}, PO={po['client']}")

        # Determine final status
        if any("Ambiguous" in e for e in rec.errors):
            rec.status = "Employee Mismatch"
        elif any("expired" in e.lower() for e in rec.errors):
            rec.status = "PO Expired"
        elif "Missing bill rate in Billing Status" in rec.errors:
            rec.status = "Billing Information Missing"
        elif "Missing timesheet" in rec.errors:
            rec.status = "Missing Timesheet"
        elif "Missing PO" in rec.errors:
            rec.status = "Missing PO"
        elif rec.errors or rec.warnings:
            rec.status = "Needs Manual Review" if rec.errors or any("Unknown leave" in w or "mismatch" in w.lower() for w in rec.warnings) else "Ready for Invoice"

        results.append(rec)

    return results
