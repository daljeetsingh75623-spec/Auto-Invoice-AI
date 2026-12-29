from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional


@dataclass
class LeaveEvaluation:
    paid_leave_days: Decimal = Decimal("0")
    unpaid_leave_days: Decimal = Decimal("0")
    unknown_leave_days: Decimal = Decimal("0")
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def evaluate_leave(
    leave_days: Optional[Decimal],
    leave_category: Optional[str],
) -> LeaveEvaluation:
    ev = LeaveEvaluation()
    days = leave_days or Decimal("0")
    if days <= Decimal("0"):
        return ev

    cat = (leave_category or "none").lower()
    if cat == "paid":
        ev.paid_leave_days = days
    elif cat == "unpaid":
        ev.unpaid_leave_days = days
    elif cat == "unknown":
        ev.unknown_leave_days = days
        ev.warnings.append(f"Unknown leave category for {days} day(s); requires manual review")
    else:
        ev.warnings.append(f"Unclassified leave ({cat}) for {days} day(s); requires manual review")
    return ev
