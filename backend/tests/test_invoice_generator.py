from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.invoice_generator import approve_invoice, finalize_invoice, prepare_invoice


def _make_tpl(path: Path, sheet_name: str) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    wb.save(path)


@pytest.fixture()
def db(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, future=True)
    with Session() as s:
        yield s, tmp_path


def test_prepare_approve_finalize_and_duplicate_protection(db):
    session, tmp_path = db
    tpl = tmp_path / "asw.xlsx"
    _make_tpl(tpl, "AS Watson")

    inv = prepare_invoice(
        db=session,
        invoice_type="ASW",
        client_name="A.S. WATSON",
        billing_period="2026-11",
        invoice_number="ASW-2026-001",
        po_number="PO-100",
        item_description="Alice - Nov 2026",
        rate=Decimal("30000"),
        qty=Decimal("1"),
        leave_deduction=Decimal("2000"),
        total_amount=Decimal("28000"),
        currency="HKD",
        template_path=tpl,
        invoice_date=date(2026, 11, 30),
    )
    assert inv.status == "prepared"
    assert inv.total_amount == Decimal("28000")

    # Duplicate invoice number must be rejected
    with pytest.raises(ValueError, match="Duplicate invoice number"):
        prepare_invoice(
            db=session,
            invoice_type="ASW",
            client_name="A.S. WATSON",
            billing_period="2026-11",
            invoice_number="ASW-2026-001",
            po_number="PO-100",
            item_description="Alice",
            rate=Decimal("30000"),
            qty=Decimal("1"),
            leave_deduction=Decimal("0"),
            total_amount=Decimal("30000"),
            currency="HKD",
            template_path=tpl,
        )

    # Cannot finalize before approval
    with pytest.raises(ValueError, match="approved"):
        finalize_invoice(session, inv.id)

    approved = approve_invoice(session, inv.id)
    assert approved.status == "approved"
    finalized = finalize_invoice(session, inv.id)
    assert finalized.status == "finalized"
