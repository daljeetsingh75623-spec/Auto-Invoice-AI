from pathlib import Path

from fastapi.testclient import TestClient
import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.main import app, get_db


@pytest.fixture()
def p11_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "p11.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    data_dir = tmp_path / "data"
    inbox_dir = data_dir / "inbox"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("INBOX_DIR", str(inbox_dir))

    (inbox_dir / "billing_status" / "2026-11").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "timesheets" / "2026-11").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "po").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "templates").mkdir(parents=True, exist_ok=True)

    wb_bs = openpyxl.Workbook()
    ws_bs = wb_bs.active
    ws_bs.title = "Nov'26"
    ws_bs.append([])
    ws_bs.append(["Emp ID", "Name of Resource", "Billing Type", "Bill Rate", "Invoicing Status", "Instructions by Client"])
    ws_bs.append(["E001", "Alice ASW", "monthly", 30000, "ASW-11-01", "ok"])
    ws_bs.append(["WIPRO", None, None, None, None, None])
    ws_bs.append(["E002", "Tyson Wipro", "monthly", 25000, "WIP-11-01", "ok"])
    ws_bs.append(["Hutchison Ports", None, None, None, None, None])
    ws_bs.append(["E003", "Bob HPH", "monthly", 40000, "HPH-11-01", "ok"])
    ws_bs.append(["E004", "NoTS User", "monthly", 35000, "HPH-11-02", "ok"])
    ws_bs.append(["E005", "NoPO User", "monthly", 35000, "HPH-11-03", "ok"])
    ws_bs.append(["DFI Retail Group", None, None, None, None, None])
    ws_bs.append(["E006", "Charlie DFI", "daily", 1500, "DFI-11-01", "ok"])
    wb_bs.save(inbox_dir / "billing_status" / "2026-11" / "bs.xlsx")

    wb_ts = openpyxl.Workbook()
    ws_ts = wb_ts.active
    ws_ts.title = "TS"
    ws_ts.append(["Emp ID", "Name", "Working Days", "Leave Days", "Leave Category"])
    ws_ts.append(["E001", "Alice ASW", 22, 0, None])
    ws_ts.append(["E002", "Tyson Wipro", 22, 0, None])
    ws_ts.append(["E003", "Bob HPH", 22, 0, None])
    ws_ts.append(["E005", "NoPO User", 22, 0, None])
    ws_ts.append(["E006", "Charlie DFI", 20, 0, None])
    wb_ts.save(inbox_dir / "timesheets" / "2026-11" / "ts.xlsx")

    wb_po = openpyxl.Workbook()
    ws_po = wb_po.active
    ws_po.title = "PO"
    ws_po.append(["PO Number", "Client", "Emp ID", "Name", "Start Date", "Expiry Date", "PO Amount", "Rate", "Currency"])
    ws_po.append(["PO-ASW", "A.S. WATSON", "E001", "Alice ASW", "2026-01-01", "2026-12-31", 500000, 30000, "HKD"])
    ws_po.append(["PO-WIP", "WIPRO", "E002", "Tyson Wipro", "2026-01-01", "2026-12-31", 500000, 25000, "HKD"])
    ws_po.append(["PO-HPH", "Hutchison Ports", "E003", "Bob HPH", "2026-01-01", "2026-12-31", 500000, 40000, "HKD"])
    ws_po.append(["PO-DFI", "DFI Retail Group", "E006", "Charlie DFI", "2026-01-01", "2026-12-31", 500000, 1500, "HKD"])
    wb_po.save(inbox_dir / "po" / "po.xlsx")

    for fname, sname in [("asw.xlsx", "AS Watson"), ("hph.xlsx", "HPH"), ("dfi.xlsx", "DFI")]:
        wb_t = openpyxl.Workbook()
        wb_t.active.title = sname
        wb_t.save(inbox_dir / "templates" / fname)

    def override_get_db():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    assert client.post("/api/ingestion/scan").status_code == 200
    assert client.post("/api/templates/scan").status_code == 200
    yield client
    app.dependency_overrides.clear()


def test_employee_specific_generation_and_blocks(p11_env):
    client = p11_env

    # 1. ASW, HPH, DFI succeed
    for emp_id, expected_amt in [("E001", "30000.00"), ("E003", "40000.00"), ("E006", "30000.00")]:
        r = client.post(f"/api/invoices/generate?billing_period=2026-11&emp_id={emp_id}&monthly_divisor=22")
        assert r.status_code == 200, r.text
        assert r.json()["final_amount"] == expected_amt

    # 2. WIPRO blocked (no template mapping)
    r_wipro = client.post("/api/invoices/generate?billing_period=2026-11&emp_id=E002&monthly_divisor=22")
    assert r_wipro.status_code == 400
    assert "WIPRO" in r_wipro.json()["detail"]

    # 3. Missing timesheet blocked
    r_nots = client.post("/api/invoices/generate?billing_period=2026-11&emp_id=E004&monthly_divisor=22")
    assert r_nots.status_code == 400
    assert "Missing timesheet" in r_nots.json()["detail"]

    # 4. Missing PO blocked
    r_nopo = client.post("/api/invoices/generate?billing_period=2026-11&emp_id=E005&monthly_divisor=22")
    assert r_nopo.status_code == 400
    assert "Missing PO" in r_nopo.json()["detail"]
