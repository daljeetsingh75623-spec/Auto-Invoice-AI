from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from .billing_engine import calculate_employee_billing
from .models import AuditLog, ValidationException
from .reconciliation import reconcile_period


def _classify_rule_id(msg: str) -> str:
    low = msg.lower()
    if "missing timesheet" in low:
        return "MISSING_TIMESHEET"
    if "missing po" in low:
        return "MISSING_PO"
    if "expired" in low:
        return "PO_EXPIRED"
    if "ambiguous" in low:
        return "EMPLOYEE_MISMATCH"
    if "missing bill_rate" in low or "missing bill rate" in low:
        return "MISSING_BILL_RATE"
    if "missing billing_type" in low:
        return "MISSING_BILLING_TYPE"
    if "monthly_divisor" in low:
        return "MISSING_MONTHLY_DIVISOR"
    if "unknown leave" in low:
        return "UNKNOWN_LEAVE_CATEGORY"
    if "rate mismatch" in low:
        return "RATE_MISMATCH"
    if "client mismatch" in low:
        return "CLIENT_MISMATCH"
    if "missing emp id" in low:
        return "MISSING_EMP_ID"
    return "VALIDATION_ISSUE"


def _upsert_exception(
    db: Session,
    billing_month: date,
    emp_id: Optional[str],
    employee_name: str,
    client: str,
    code: str,
    severity: str,
    message: str,
    source_filename: Optional[str] = None,
) -> ValidationException:
    existing = (
        db.query(ValidationException)
        .filter(
            ValidationException.billing_month == billing_month,
            ValidationException.emp_id == emp_id,
            ValidationException.employee_name == employee_name,
            ValidationException.exception_code == code,
            ValidationException.resolution_status == "open",
        )
        .first()
    )
    if existing:
        return existing

    exc = ValidationException(
        emp_id=emp_id,
        employee_name=employee_name,
        client=client,
        billing_month=billing_month,
        exception_code=code,
        severity=severity,
        message=message,
        source_filename=source_filename,
        is_blocking=(severity == "critical"),
        resolution_status="open",
    )
    db.add(exc)
    db.flush()
    return exc


def validate_period(
    db: Session,
    billing_records: list[dict[str, Any]],
    timesheet_records: list[dict[str, Any]],
    po_records: list[dict[str, Any]],
    billing_month: date,
    configured_divisor: Optional[Decimal] = None,
) -> dict[str, Any]:
    ts_hours_by_id = {t["emp_id"].strip(): t.get("working_hours") for t in timesheet_records if t.get("emp_id")}
    reconciled = reconcile_period(billing_records, timesheet_records, po_records, billing_month)

    employee_results: list[dict[str, Any]] = []
    ready_count = 0
    review_count = 0
    blocked_count = 0
    critical_count = 0
    warning_count = 0

    for r in reconciled:
        hrs = ts_hours_by_id.get(r.emp_id.strip()) if r.emp_id else None
        calc = calculate_employee_billing(r, working_hours=hrs, configured_divisor=configured_divisor)

        for err in calc.errors:
            code = _classify_rule_id(err)
            _upsert_exception(db, billing_month, r.emp_id, r.name, r.client, code, "critical", err)
            critical_count += 1

        for warn in calc.warnings:
            code = _classify_rule_id(warn)
            _upsert_exception(db, billing_month, r.emp_id, r.name, r.client, code, "warning", warn)
            warning_count += 1

        if calc.errors:
            readiness = "Blocked"
            blocked_count += 1
        elif calc.warnings:
            readiness = "Requires Manual Review"
            review_count += 1
        else:
            readiness = "Ready for Review"
            ready_count += 1

        employee_results.append({
            "emp_id": r.emp_id,
            "name": r.name,
            "client": r.client,
            "readiness": readiness,
            "errors": calc.errors,
            "warnings": calc.warnings,
            "final_amount": str(calc.final_amount) if calc.final_amount is not None else None,
            "currency": calc.currency,
        })

    db.commit()
    return {
        "billing_period": billing_month.strftime("%Y-%m"),
        "summary": {
            "total_checked": len(employee_results),
            "ready_for_review": ready_count,
            "requires_manual_review": review_count,
            "blocked": blocked_count,
            "critical_errors": critical_count,
            "warnings": warning_count,
        },
        "employees": employee_results,
    }


def resolve_exception(
    db: Session,
    exception_id: int,
    resolution_notes: str,
    resolved_by: Optional[int] = None,
) -> ValidationException:
    exc = db.query(ValidationException).filter(ValidationException.id == exception_id).first()
    if not exc:
        raise ValueError("Exception not found")
    if not resolution_notes or not resolution_notes.strip():
        raise ValueError("Resolution notes are required")

    before = {"resolution_status": exc.resolution_status, "override_reason": exc.override_reason}
    exc.resolution_status = "resolved"
    exc.override_reason = resolution_notes.strip()
    exc.overridden_by = resolved_by
    exc.overridden_at = datetime.utcnow()

    db.add(
        AuditLog(
            user_id=resolved_by,
            action="resolve_exception",
            entity_type="validation_exception",
            entity_id=str(exc.id),
            before_json=before,
            after_json={"resolution_status": "resolved", "override_reason": exc.override_reason},
            reason=exc.override_reason,
        )
    )
    db.commit()
    db.refresh(exc)
    return exc
