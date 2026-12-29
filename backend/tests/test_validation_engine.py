from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.models import AuditLog, ValidationException
from backend.app.validation_engine import resolve_exception, validate_period


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, future=True)
    with Session() as s:
        yield s


def test_validation_engine_readiness_and_exception_resolution(db):
    billing = [
        {"emp_id": "E001", "name": "Alice", "client": "ASW", "bill_rate": Decimal("30000"), "currency": "HKD", "billing_type": "monthly"},
        {"emp_id": "E002", "name": "Bob", "client": "HPH", "bill_rate": Decimal("40000"), "currency": "HKD", "billing_type": "monthly"},
        {"emp_id": "E003", "name": "Charlie", "client": "DFI", "bill_rate": None, "currency": "HKD", "billing_type": "monthly"},
    ]
    timesheets = [
        {"emp_id": "E001", "name": "Alice", "working_days": Decimal("22"), "leave_days": Decimal("0"), "leave_category": "none"},
        {"emp_id": "E002", "name": "Bob", "working_days": Decimal("20"), "leave_days": Decimal("1"), "leave_category": "unknown"},
    ]
    pos = [
        {
            "po_number": "PO-100",
            "client": "ASW",
            "start_date": date(2026, 1, 1),
            "expiry_date": date(2026, 12, 31),
            "total_amount": Decimal("500000"),
            "employees": [
                {"emp_id": "E001", "name": "Alice", "rate": Decimal("30000")},
                {"emp_id": "E002", "name": "Bob", "rate": Decimal("38000")},  # rate mismatch
            ],
        },
    ]

    res = validate_period(db, billing, timesheets, pos, date(2026, 11, 1), configured_divisor=Decimal("22"))
    assert res["summary"]["total_checked"] == 3
    assert res["summary"]["ready_for_review"] == 1
    assert res["summary"]["requires_manual_review"] == 1
    assert res["summary"]["blocked"] == 1

    excs = db.query(ValidationException).all()
    assert len(excs) >= 2

    target = excs[0]
    resolved = resolve_exception(db, target.id, "Verified with client")
    assert resolved.resolution_status == "resolved"
    assert resolved.override_reason == "Verified with client"
    assert db.query(AuditLog).filter(AuditLog.entity_id == str(target.id)).count() == 1
