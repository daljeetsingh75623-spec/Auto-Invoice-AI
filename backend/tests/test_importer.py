from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.importer import import_workbook
from backend.app.models import BillingStatusRow


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, future=True)
    with Session() as session:
        yield session


def test_import_synthetic_workbook(tmp_path: Path, db_session):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Nov'26"
    ws.append([])  # row 1 blank
    ws.append(["Emp ID", "Name of Resource", "Bill Rate", "Invoicing Status", "Instructions by Client", "Actual Invoicing", "Comments"])
    # Default client A.S. WATSON
    ws.append(["E001", "Alice Smith", 30000, "ASW-2026-01", "Both resources on one invoice", 60000, "ok"])
    ws.append([None, "Bob Jones", 30000, "ASW202601", None, None, None])  # inherits 'both' note + missing emp_id + normalized shared invoice
    # Client block 2: WIPRO
    ws.append(["WIPRO", None, None, None, None, None, None])
    ws.append(["E003", "Charlie Lee", "USD 4,500", "-", None, None, None])  # unexplained no invoice

    # Hidden tab should be skipped by default
    hidden = wb.create_sheet("HiddenTab")
    hidden.sheet_state = "hidden"
    hidden.append(["Emp ID", "Name of Resource"])

    xlsx_path = tmp_path / "synthetic.xlsx"
    wb.save(xlsx_path)

    res = import_workbook(db_session, xlsx_path, billing_month=date(2026, 11, 1))
    assert "HiddenTab" not in res["sheets"]
    sheet_res = res["sheets"]["Nov'26"]
    assert sheet_res["rows_imported"] == 3
    assert sheet_res["by_client"] == {"A.S. WATSON": 2, "WIPRO": 1}

    codes = [e["code"] for e in sheet_res["errors"]]
    assert "missing_emp_id" in codes
    assert "unexplained_no_invoice" in codes
    assert "possible_shared_invoice" in codes

    rows = db_session.query(BillingStatusRow).order_by(BillingStatusRow.id).all()
    assert len(rows) == 3
    assert rows[1].raw_instruction_text == "Both resources on one invoice"
    assert rows[2].currency == "USD"
    assert rows[2].bill_rate == Decimal("4500")


def test_decimal_round_trip_and_fk_pragma(tmp_path: Path):
    from sqlalchemy import event, text
    from backend.app.models import Client

    db_file = tmp_path / "test_exact.db"
    eng = create_engine(f"sqlite:///{db_file}", future=True)

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _):
        c = dbapi_conn.cursor()
        c.execute("PRAGMA foreign_keys=ON")
        c.close()

    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(bind=eng, future=True)
    with Session() as s:
        fk_val = s.execute(text("PRAGMA foreign_keys")).scalar()
        assert fk_val == 1

        client = Client(name="Exact Test Client")
        s.add(client)
        s.flush()

        exact_val = Decimal("1234567890.1234")
        row = BillingStatusRow(
            import_id=1,  # will fail FK if we don't create import, so create import first
            client_id=client.id,
            raw_name="Test",
            bill_rate=exact_val,
            currency="HKD",
        )
        from backend.app.models import BillingStatusImport
        imp = BillingStatusImport(sheet_name="Nov'26")
        s.add(imp)
        s.flush()
        row.import_id = imp.id
        s.add(row)
        s.commit()

    with Session() as s2:
        loaded = s2.query(BillingStatusRow).first()
        assert isinstance(loaded.bill_rate, Decimal)
        assert loaded.bill_rate == Decimal("1234567890.1234")
