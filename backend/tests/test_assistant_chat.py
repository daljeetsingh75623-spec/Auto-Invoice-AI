from datetime import date
from decimal import Decimal
from pathlib import Path

from pypdf import PdfWriter
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.assistant_service import run_assistant_chat
from backend.app.db import Base
from backend.app.models import (
    Client,
    IngestedFile,
    Invoice,
    InvoiceLineCalculation,
    PODocument,
    POPersonLink,
    Person,
    Timesheet,
)


def _make_pdf(path: Path, pages: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    with path.open("wb") as f:
        w.write(f)
    return path


def _reg_file(db, path: Path, category: str, idx: int) -> IngestedFile:
    f = IngestedFile(
        source_type="test",
        category=category,
        billing_period="2026-11",
        filename=path.name,
        sha256_hash=f"h_{category}_{idx}_{path.name}",
        file_size=path.stat().st_size,
        mime_type="application/pdf",
        storage_path=str(path),
        status="parsed",
    )
    db.add(f)
    db.flush()
    return f


def _setup_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_assistant_success_preview_then_confirm(tmp_path: Path):
    db = _setup_db()
    client = Client(name="A.S. WATSON", default_currency="HKD")
    p1 = Person(canonical_name="Ayisham Ahmad")
    db.add_all([client, p1])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", 1)
    ts_pdf = _make_pdf(tmp_path / "ts.pdf", 2)
    po_pdf = _make_pdf(tmp_path / "po.pdf", 3)
    f_ts = _reg_file(db, ts_pdf, "timesheet", 1)
    f_po = _reg_file(db, po_pdf, "po", 2)

    inv = Invoice(invoice_number="ASW-AYI-1", client_id=client.id, billing_month=date(2026, 11, 1), status="prepared", currency="HKD", total_amount=Decimal("50000"), pdf_path=str(inv_pdf))
    db.add(inv)
    db.flush()
    db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("50000")))
    db.add(Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts.id))
    po = PODocument(po_number="PO-AYI", client_id=client.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
    db.add(po)
    db.flush()
    db.add(POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)))
    db.commit()

    fake_llm = lambda msg: {"name": "Ayisham", "month": "2026-11"}
    prev = run_assistant_chat(db, "Generate Ayisham's invoice for November 2026", confirm=False, llm_tool_planner=fake_llm)
    assert prev["type"] == "preview"
    assert prev["preview"]["person"] == "Ayisham Ahmad"

    gen = run_assistant_chat(db, "Generate Ayisham's invoice for November 2026", confirm=True, llm_tool_planner=fake_llm)
    assert gen["type"] == "generated"
    assert gen["invoice"]["preview_url"] == f"/api/invoices/{inv.id}/pdf"
    assert gen["invoice"]["download_url"] == f"/api/invoices/{inv.id}/pdf?download=true"


def test_assistant_ambiguous_name():
    db = _setup_db()
    db.add_all([Person(canonical_name="Ravi Kumar Verma"), Person(canonical_name="Ravi Kumar Reddy")])
    db.commit()

    fake_llm = lambda msg: {"name": "Ravi Kumar", "month": "2026-11"}
    res = run_assistant_chat(db, "Generate Ravi Kumar for November 2026", llm_tool_planner=fake_llm)
    assert res["type"] == "clarification"
    assert "Ravi Kumar Verma" in res["message"]
    assert "Ravi Kumar Reddy" in res["message"]


def test_assistant_missing_document():
    db = _setup_db()
    db.add(Person(canonical_name="Ayisham Ahmad"))
    db.commit()

    fake_llm = lambda msg: {"name": "Ayisham", "month": "2026-11"}
    res = run_assistant_chat(db, "Generate Ayisham for November 2026", llm_tool_planner=fake_llm)
    assert res["type"] == "blocked"
    assert any("Missing timesheet" in m for m in res["missing"])


def test_assistant_shared_invoice(tmp_path: Path):
    db = _setup_db()
    client = Client(name="ASW", default_currency="HKD")
    p1 = Person(canonical_name="Praveen Kumar")
    p2 = Person(canonical_name="Ravi Kumar Verma")
    db.add_all([client, p1, p2])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", 1)
    ts1 = _make_pdf(tmp_path / "ts1.pdf", 1)
    ts2 = _make_pdf(tmp_path / "ts2.pdf", 1)
    po_pdf = _make_pdf(tmp_path / "po.pdf", 2)
    f_ts1 = _reg_file(db, ts1, "timesheet", 1)
    f_ts2 = _reg_file(db, ts2, "timesheet", 2)
    f_po = _reg_file(db, po_pdf, "po", 3)

    inv = Invoice(invoice_number="ASW-SH-1", client_id=client.id, billing_month=date(2026, 11, 1), status="prepared", currency="HKD", total_amount=Decimal("2000"), pdf_path=str(inv_pdf))
    db.add(inv)
    db.flush()
    db.add_all([
        InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("1000")),
        InvoiceLineCalculation(invoice_id=inv.id, person_id=p2.id, inputs_json={}, computed_amount=Decimal("1000")),
        Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts1.id),
        Timesheet(person_id=p2.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts2.id),
    ])
    po = PODocument(po_number="PO-SH", client_id=client.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
    db.add(po)
    db.flush()
    db.add_all([
        POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)),
        POPersonLink(po_document_id=po.id, person_id=p2.id, effective_from=date(2026, 1, 1)),
    ])
    db.commit()

    fake_llm = lambda msg: {"name": "Praveen", "month": "2026-11"}
    res = run_assistant_chat(db, "Generate Praveen for November 2026", confirm=True, llm_tool_planner=fake_llm)
    assert res["type"] == "generated"
    assert "Ravi Kumar Verma" in res["message"]
    assert res["invoice"]["shared_with"] == ["Ravi Kumar Verma"]


def test_assistant_duplicate_request(tmp_path: Path):
    db = _setup_db()
    client = Client(name="ASW", default_currency="HKD")
    p1 = Person(canonical_name="Ayisham Ahmad")
    db.add_all([client, p1])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", 1)
    inv = Invoice(invoice_number="ASW-DUP-1", client_id=client.id, billing_month=date(2026, 11, 1), status="approved", currency="HKD", total_amount=Decimal("50000"), pdf_path=str(inv_pdf))
    db.add(inv)
    db.flush()
    db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("50000")))
    db.commit()

    fake_llm = lambda msg: {"name": "Ayisham", "month": "2026-11"}
    res = run_assistant_chat(db, "Generate Ayisham for November 2026", confirm=True, llm_tool_planner=fake_llm)
    assert res["type"] == "generated"
    assert "already exists" in res["message"]
    assert res["invoice"]["invoice_number"] == "ASW-DUP-1"
