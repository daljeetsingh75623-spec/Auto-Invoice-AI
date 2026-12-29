from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.invoice_generator import TEMPLATE_CELL_MAPS, approve_invoice, finalize_invoice, prepare_invoice
from backend.app.main import app, get_db
from backend.app.models import AuditLog
from backend.app.template_manager import scan_templates_folder


@pytest.fixture()
def e2e_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "e2e.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    data_dir = tmp_path / "data"
    inbox_dir = data_dir / "inbox"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("INBOX_DIR", str(inbox_dir))

    def override_get_db():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    yield client, Session, inbox_dir, data_dir
    app.dependency_overrides.clear()


def test_real_templates_hph_asw_dfi_generation(e2e_env):
    _, Session, _, data_dir = e2e_env
    hph_tpl = Path("Invoice_Final4/template.xlsm")
    dfi_tpl = Path("Invoice_Final4/DFI.xlsm")
    if not hph_tpl.exists() or not dfi_tpl.exists():
        pytest.skip("Real templates not found in Invoice_Final4/")

    with Session() as db:
        for ttype, tpl, inv_no, client_name in [
            ("HPH", hph_tpl, "HPH2026-27_99", "Hutchison Ports"),
            ("ASW", hph_tpl, "ASW-2026-27-999", "A.S. WATSON"),
            ("DFI", dfi_tpl, "2026-27/99", "DFI Retail Group"),
        ]:
            inv = prepare_invoice(
                db=db,
                invoice_type=ttype,
                client_name=client_name,
                billing_period="2026-11",
                invoice_number=inv_no,
                po_number="PO-E2E-1",
                item_description="E2E Contractor Services",
                rate=Decimal("30000"),
                qty=Decimal("1"),
                leave_deduction=Decimal("0"),
                total_amount=Decimal("30000"),
                currency="HKD",
                template_path=tpl,
                invoice_date=date(2026, 11, 30),
            )
            assert inv.status == "prepared"
            assert inv.pdf_path and Path(inv.pdf_path).exists()
            assert Path(inv.pdf_path).stat().st_size > 0

            approve_invoice(db, inv.id)
            fin = finalize_invoice(db, inv.id)
            assert fin.status == "finalized"
            assert db.query(AuditLog).filter(AuditLog.entity_id == str(inv.id)).count() == 3


def test_full_api_e2e_workflow(e2e_env):
    client, _, inbox_dir, _ = e2e_env

    # 1. Stage inbox files
    (inbox_dir / "billing_status" / "2026-11").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "timesheets" / "2026-11").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "po").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "templates").mkdir(parents=True, exist_ok=True)

    wb_bs = openpyxl.Workbook()
    ws_bs = wb_bs.active
    ws_bs.title = "Nov'26"
    ws_bs.append([])
    ws_bs.append(["Emp ID", "Name of Resource", "Billing Type", "Bill Rate", "Invoicing Status", "Instructions by Client"])
    ws_bs.append(["E001", "Alice", "monthly", 30000, "ASW-E2E-1", "ok"])
    wb_bs.save(inbox_dir / "billing_status" / "2026-11" / "bs.xlsx")

    wb_ts = openpyxl.Workbook()
    ws_ts = wb_ts.active
    ws_ts.title = "TS"
    ws_ts.append(["Emp ID", "Name", "Working Days", "Leave Days", "Leave Category"])
    ws_ts.append(["E001", "Alice", 22, 0, "None"])
    wb_ts.save(inbox_dir / "timesheets" / "2026-11" / "ts.xlsx")

    wb_po = openpyxl.Workbook()
    ws_po = wb_po.active
    ws_po.title = "PO"
    ws_po.append(["PO Number", "Client", "Emp ID", "Name", "Start Date", "Expiry Date", "PO Amount", "Rate", "Currency"])
    ws_po.append(["PO-E2E", "A.S. WATSON", "E001", "Alice", "2026-01-01", "2026-12-31", 500000, 30000, "HKD"])
    wb_po.save(inbox_dir / "po" / "po.xlsx")

    wb_tpl = openpyxl.Workbook()
    wb_tpl.active.title = "AS Watson"
    wb_tpl.save(inbox_dir / "templates" / "asw.xlsx")

    # 2. Run pipeline via API
    assert client.post("/api/ingestion/scan").status_code == 200
    assert client.post("/api/templates/scan").status_code == 200
    assert client.post("/api/reconciliation/run?billing_period=2026-11").status_code == 200
    assert client.post("/api/billing/calculate?billing_period=2026-11&monthly_divisor=22").status_code == 200

    val_res = client.post("/api/validation/run?billing_period=2026-11&monthly_divisor=22")
    assert val_res.status_code == 200
    assert val_res.json()["summary"]["blocked"] == 0, val_res.json()

    prep = client.post(
        "/api/invoices/prepare?invoice_type=ASW&client_name=A.S.%20WATSON&billing_period=2026-11&invoice_number=ASW-E2E-1&rate=30000&total_amount=30000"
    )
    assert prep.status_code == 200
    inv_id = prep.json()["id"]

    assert client.post(f"/api/invoices/{inv_id}/approve").status_code == 200
    assert client.post(f"/api/invoices/{inv_id}/finalize").status_code == 200
    assert client.get(f"/api/invoices/{inv_id}/pdf").status_code == 200
