from decimal import Decimal

from backend.app.billing_engine import calculate_employee_billing
from backend.app.reconciliation import EmployeeReconciliation


def _rec(**kwargs) -> EmployeeReconciliation:
    defaults = dict(
        emp_id="E001",
        name="Alice",
        client="ASW",
        status="Ready for Invoice",
        bill_rate=Decimal("30000"),
        currency="HKD",
        billing_type="monthly",
        timesheet_matched=True,
        po_matched=True,
        po_number="PO-100",
        working_days=Decimal("22"),
        leave_days=Decimal("0"),
        leave_category="none",
        errors=[],
        warnings=[],
    )
    defaults.update(kwargs)
    return EmployeeReconciliation(**defaults)


def test_monthly_billing_paid_and_unpaid_leave():
    paid = calculate_employee_billing(_rec(leave_days=Decimal("2"), leave_category="paid"), configured_divisor=Decimal("22"))
    assert paid.validation_status == "Valid"
    assert paid.leave_deduction == Decimal("0.00")
    assert paid.final_amount == Decimal("30000.00")

    unpaid = calculate_employee_billing(_rec(leave_days=Decimal("2"), leave_category="unpaid"), configured_divisor=Decimal("22"))
    assert unpaid.validation_status == "Valid"
    assert unpaid.leave_deduction == Decimal("2727.27")
    assert unpaid.final_amount == Decimal("27272.73")


def test_daily_and_hourly_billing_and_no_double_deduction():
    daily_excl = calculate_employee_billing(
        _rec(billing_type="daily", bill_rate=Decimal("1500"), working_days=Decimal("20"), leave_days=Decimal("2"), leave_category="unpaid"),
        unpaid_already_excluded=True,
    )
    assert daily_excl.final_amount == Decimal("30000.00")
    assert daily_excl.leave_deduction == Decimal("0.00")

    daily_incl = calculate_employee_billing(
        _rec(billing_type="daily", bill_rate=Decimal("1500"), working_days=Decimal("22"), leave_days=Decimal("2"), leave_category="unpaid"),
        unpaid_already_excluded=False,
    )
    assert daily_incl.final_amount == Decimal("30000.00")
    assert daily_incl.leave_deduction == Decimal("3000.00")

    hourly = calculate_employee_billing(
        _rec(billing_type="hourly", bill_rate=Decimal("250.50"), currency="USD"),
        working_hours=Decimal("160"),
    )
    assert hourly.currency == "USD"
    assert hourly.final_amount == Decimal("40080.00")


def test_validation_blocks_missing_divisor_rate_and_flags_unknown_leave():
    no_div = calculate_employee_billing(_rec(billing_type="monthly"), configured_divisor=None)
    assert no_div.validation_status == "Blocked"

    no_rate = calculate_employee_billing(_rec(bill_rate=None), configured_divisor=Decimal("22"))
    assert no_rate.validation_status == "Blocked"

    unk_leave = calculate_employee_billing(_rec(leave_days=Decimal("1"), leave_category="unknown"), configured_divisor=Decimal("22"))
    assert unk_leave.validation_status == "Warning"
    assert any("Unknown leave" in w for w in unk_leave.warnings)
