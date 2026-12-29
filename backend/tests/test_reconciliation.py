from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.main import app, get_db
from backend.app.reconciliation import reconcile_period


def test_reconcile_period_statuses_and_multi_po():
    billing = [
        {"emp_id": "E001", "name": "Alice", "client": "ASW", "bill_rate": Decimal("30000"), "currency": "HKD", "billing_type": "monthly"},
        {"emp_id": "E002", "name": "Bob", "client": "HPH", "bill_rate": Decimal("40000"), "currency": "HKD", "billing_type": "monthly"},
        {"emp_id": "E003", "name": "Charlie", "client": "HPH", "bill_rate": Decimal("45000"), "currency": "HKD", "billing_type": "monthly"},
        {"emp_id": "E004", "name": "Diana", "client": "DFI", "bill_rate": Decimal("2500"), "currency": "USD", "billing_type": "daily"},
    ]
    timesheets = [
        {"emp_id": "E001", "name": "Alice", "working_days": Decimal("22"), "leave_days": Decimal("0"), "leave_category": "none"},
        {"emp_id": "E002", "name": "Bob", "working_days": Decimal("20"), "leave_days": Decimal("2"), "leave_category": "paid"},
        {"emp_id": "E003", "name": "Charlie", "working_days": Decimal("21"), "leave_days": Decimal("1"), "leave_category": "unknown"},
    ]
    pos = [
        {
            "po_number": "PO-100",
            "client": "ASW",
            "start_date": date(2026, 1, 1),
            "expiry_date": date(2026, 12, 31),
            "total_amount": Decimal("500000"),
            "employees": [{"emp_id": "E001", "name": "Alice", "rate": Decimal("30000")}],
        },
        {
            "po_number": "PO-200",
            "client": "HPH",
            "start_date": date(2026, 1, 1),
            "expiry_date": date(2026, 10, 31),  # expired for Nov 2026
            "total_amount": Decimal("900000"),
            "employees": [
                {"emp_id": "E002", "name": "Bob", "rate": Decimal("40000")},
                {"emp_id": "E003", "name": "Charlie", "rate": Decimal("42000")},  # rate mismatch
            ],
        },
    ]

    res = reconcile_period(billing, timesheets, pos, date(2026, 11, 1))
    assert res[0].status == "Ready for Invoice"
    assert res[1].status == "PO Expired"
    assert res[2].status == "PO Expired"
    assert any("Rate mismatch" in w for w in res[2].warnings)
    assert res[3].status == "Missing Timesheet"


def test_template_upload_and_replacement(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "tpl.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))

    def override_get_db():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        r1 = client.post("/api/templates/upload", files={"file": ("tpl_v1.xlsx", b"PK\x03\x04v1", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        assert r1.status_code == 200
        assert r1.json()["version"] == 1

        r2 = client.post("/api/templates/upload", files={"file": ("tpl_v2.xlsm", b"PK\x03\x04v2", "application/vnd.ms-excel.sheet.macroEnabled.12")})
        assert r2.status_code == 200
        assert r2.json()["version"] == 2

        tpls = client.get("/api/templates").json()
        assert len(tpls) == 2
        assert tpls[0]["is_active"] is True
        assert tpls[1]["is_active"] is False
    finally:
        app.dependency_overrides.clear()
