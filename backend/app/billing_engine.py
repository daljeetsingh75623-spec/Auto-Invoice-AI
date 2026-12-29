from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from .leave_engine import evaluate_leave
from .reconciliation import EmployeeReconciliation

CENT = Decimal("0.01")


@dataclass
class BillingCalculation:
    emp_id: Optional[str]
    name: str
    client: str
    po_number: Optional[str]
    billing_type: Optional[str]
    bill_rate: Optional[Decimal]
    currency: str
    monthly_divisor: Optional[Decimal]
    working_days: Optional[Decimal]
    working_hours: Optional[Decimal]
    paid_leave_days: Decimal
    unpaid_leave_days: Decimal
    billable_units: Optional[Decimal]
    gross_amount: Optional[Decimal]
    leave_deduction: Decimal
    final_amount: Optional[Decimal]
    validation_status: str  # Valid | Warning | Blocked
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sources: dict[str, Any] = field(default_factory=dict)


def calculate_employee_billing(
    rec: EmployeeReconciliation,
    working_hours: Optional[Decimal] = None,
    configured_divisor: Optional[Decimal] = None,
    unpaid_already_excluded: bool = True,
) -> BillingCalculation:
    leave_ev = evaluate_leave(rec.leave_days, rec.leave_category)
    errors = list(rec.errors) + list(leave_ev.errors)
    warnings = list(rec.warnings) + list(leave_ev.warnings)

    btype = (rec.billing_type or "").strip().lower() or None
    if not btype:
        errors.append("Missing billing_type (must be explicit: monthly, daily, or hourly)")
    if rec.bill_rate is None:
        errors.append("Missing bill_rate")

    gross: Optional[Decimal] = None
    deduction = Decimal("0.00")
    final: Optional[Decimal] = None
    billable_units: Optional[Decimal] = None

    if not errors and rec.bill_rate is not None and btype:
        if btype == "monthly":
            if configured_divisor is None or configured_divisor <= Decimal("0"):
                errors.append("Missing or invalid monthly_divisor for monthly billing")
            else:
                billable_units = Decimal("1")
                gross = rec.bill_rate.quantize(CENT, rounding=ROUND_HALF_UP)
                if leave_ev.unpaid_leave_days > Decimal("0"):
                    deduction = (rec.bill_rate * leave_ev.unpaid_leave_days / configured_divisor).quantize(
                        CENT, rounding=ROUND_HALF_UP
                    )
                final = max(gross - deduction, Decimal("0.00")).quantize(CENT, rounding=ROUND_HALF_UP)

        elif btype == "daily":
            if rec.working_days is None:
                errors.append("Missing working_days for daily billing")
            else:
                units = rec.working_days
                if not unpaid_already_excluded and leave_ev.unpaid_leave_days > Decimal("0"):
                    units = max(units - leave_ev.unpaid_leave_days, Decimal("0"))
                    deduction = (rec.bill_rate * leave_ev.unpaid_leave_days).quantize(CENT, rounding=ROUND_HALF_UP)
                billable_units = units
                gross = (rec.bill_rate * units).quantize(CENT, rounding=ROUND_HALF_UP)
                final = gross

        elif btype == "hourly":
            if working_hours is None:
                errors.append("Missing working_hours for hourly billing")
            else:
                billable_units = working_hours
                gross = (rec.bill_rate * working_hours).quantize(CENT, rounding=ROUND_HALF_UP)
                final = gross

        else:
            errors.append(f"Unsupported billing_type: {btype!r}")

    if errors:
        v_status = "Blocked"
    elif warnings:
        v_status = "Warning"
    else:
        v_status = "Valid"

    return BillingCalculation(
        emp_id=rec.emp_id,
        name=rec.name,
        client=rec.client,
        po_number=rec.po_number,
        billing_type=btype,
        bill_rate=rec.bill_rate,
        currency=rec.currency,
        monthly_divisor=configured_divisor if btype == "monthly" else None,
        working_days=rec.working_days,
        working_hours=working_hours,
        paid_leave_days=leave_ev.paid_leave_days,
        unpaid_leave_days=leave_ev.unpaid_leave_days,
        billable_units=billable_units,
        gross_amount=gross,
        leave_deduction=deduction,
        final_amount=final,
        validation_status=v_status,
        errors=errors,
        warnings=warnings,
        sources={
            "reconciliation_status": rec.status,
            "unpaid_already_excluded": unpaid_already_excluded,
        },
    )
