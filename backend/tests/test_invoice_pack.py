from datetime import date
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.invoice_pack import generate_invoice_pack, sanitize_pack_filename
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


def _make_pdf(path: Path, num_pages: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=200, height=200)
    with path.open("wb") as f:
        writer.write(f)
    return path


def _reg_file(db, path: Path, category: str, idx: int) -> IngestedFile:
    f = IngestedFile(
        source_type="test",
        category=category,
        billing_period="2026-11",
        filename=path.name,
        sha256_hash=f"hash_{category}_{idx}_{path.name}",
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


def test_pack_page_order_and_filename(tmp_path: Path):
    db = _setup_db()
    client = Client(name="A.S. WATSON", default_currency="HKD")
    p1 = Person(canonical_name="Alice")
    db.add_all([client, p1])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", num_pages=1)
    ts_pdf = _make_pdf(tmp_path / "ts1.pdf", num_pages=2)
    po_pdf = _make_pdf(tmp_path / "po1.pdf", num_pages=3)

    f_ts = _reg_file(db, ts_pdf, "timesheet", 1)
    f_po = _reg_file(db, po_pdf, "po", 2)

    inv = Invoice(
        invoice_number="ASW/2026-27/100",
        client_id=client.id,
        billing_month=date(2026, 11, 1),
        status="prepared",
        currency="HKD",
        total_amount=Decimal("1000"),
        pdf_path=str(inv_pdf),
    )
    db.add(inv)
    db.flush()

    db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("1000")))
    db.add(Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts.id))
    po = PODocument(po_number="PO-1", client_id=client.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
    db.add(po)
    db.flush()
    db.add(POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)))
    db.commit()

    res = generate_invoice_pack(db, inv.id, output_dir=tmp_path / "packs")
    assert res["created"] is True
    assert res["page_count"] == 6  # 1 (inv) + 2 (ts) + 3 (po)
    assert res["filename"] == sanitize_pack_filename("ASW/2026-27/100", "A.S. WATSON", "2026-11")
    reader = PdfReader(res["pack_path"])
    assert len(reader.pages) == 6


def test_shared_invoice_includes_shared_po_once(tmp_path: Path):
    db = _setup_db()
    client = Client(name="ASW", default_currency="HKD")
    p1 = Person(canonical_name="Alice")
    p2 = Person(canonical_name="Bob")
    db.add_all([client, p1, p2])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", num_pages=1)
    ts1_pdf = _make_pdf(tmp_path / "ts1.pdf", num_pages=1)
    ts2_pdf = _make_pdf(tmp_path / "ts2.pdf", num_pages=2)
    shared_po_pdf = _make_pdf(tmp_path / "shared_po.pdf", num_pages=4)

    f_ts1 = _reg_file(db, ts1_pdf, "timesheet", 1)
    f_ts2 = _reg_file(db, ts2_pdf, "timesheet", 2)
    f_po = _reg_file(db, shared_po_pdf, "po", 3)

    inv = Invoice(
        invoice_number="ASW-SHARED-1",
        client_id=client.id,
        billing_month=date(2026, 11, 1),
        status="prepared",
        currency="HKD",
        total_amount=Decimal("3000"),
        pdf_path=str(inv_pdf),
    )
    db.add(inv)
    db.flush()

    db.add_all([
        InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("1000")),
        InvoiceLineCalculation(invoice_id=inv.id, person_id=p2.id, inputs_json={}, computed_amount=Decimal("2000")),
        Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts1.id),
        Timesheet(person_id=p2.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts2.id),
    ])
    po = PODocument(po_number="PO-SHARED", client_id=client.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
    db.add(po)
    db.flush()
    db.add_all([
        POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)),
        POPersonLink(po_document_id=po.id, person_id=p2.id, effective_from=date(2026, 1, 1)),
    ])
    db.commit()

    res = generate_invoice_pack(db, inv.id, output_dir=tmp_path / "packs")
    assert res["created"] is True
    # 1 (inv) + 1 (ts1) + 4 (shared_po once) + 2 (ts2) = 8 pages
    assert res["page_count"] == 8


def test_missing_or_expired_documents_blocks_pack(tmp_path: Path):
    db = _setup_db()
    client = Client(name="ASW", default_currency="HKD")
    p1 = Person(canonical_name="Alice")
    db.add_all([client, p1])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", num_pages=1)
    f_po = _reg_file(db, inv_pdf, "po", 1)

    inv = Invoice(
        invoice_number="ASW-MISS-1",
        client_id=client.id,
        billing_month=date(2026, 11, 1),
        status="prepared",
        currency="HKD",
        total_amount=Decimal("1000"),
        pdf_path=str(inv_pdf),
    )
    db.add(inv)
    db.flush()

    db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("1000")))
    po = PODocument(po_number="PO-EXP", client_id=client.id, start_date=date(2025, 1, 1), expiry_date=date(2025, 12, 31), ingested_file_id=f_po.id)
    db.add(po)
    db.flush()
    db.add(POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)))
    db.commit()

    res = generate_invoice_pack(db, inv.id, output_dir=tmp_path / "packs")
    assert res["created"] is False
    assert res["pack_path"] is None
    assert len(res["missing"]) == 2
    assert any("Missing timesheet" in m for m in res["missing"])
    assert any("Expired PO" in m for m in res["missing"])


def test_unconfirmed_document_blocks_pack(tmp_path: Path):
    db = _setup_db()
    client = Client(name="ASW", default_currency="HKD")
    p1 = Person(canonical_name="Alice")
    db.add_all([client, p1])
    db.flush()

    inv_pdf = _make_pdf(tmp_path / "inv.pdf", num_pages=1)
    ts_pdf = _make_pdf(tmp_path / "ts.pdf", num_pages=1)
    po_pdf = _make_pdf(tmp_path / "po.pdf", num_pages=1)

    f_ts = _reg_file(db, ts_pdf, "timesheet", 1)
    f_ts.status = "unmatched"
    f_po = _reg_file(db, po_pdf, "po", 2)
    f_po.status = "pending"

    inv = Invoice(
        invoice_number="ASW-UNCONF-1",
        client_id=client.id,
        billing_month=date(2026, 11, 1),
        status="prepared",
        currency="HKD",
        total_amount=Decimal("1000"),
        pdf_path=str(inv_pdf),
    )
    db.add(inv)
    db.flush()

    db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("1000")))
    db.add(Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts.id))
    po = PODocument(po_number="PO-UNCONF", client_id=client.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
    db.add(po)
    db.flush()
    db.add(POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)))
    db.commit()

    res = generate_invoice_pack(db, inv.id, output_dir=tmp_path / "packs")
    assert res["created"] is False
    assert res["pack_path"] is None
    assert any("Unconfirmed timesheet match" in m for m in res["missing"])
    assert any("Unconfirmed PO match" in m for m in res["missing"])


from io import BytesIO
from fastapi.testclient import TestClient
from backend.app.main import app, get_db


def test_e2e_pack_and_download_endpoint(tmp_path: Path):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        client_row = Client(name="A.S. WATSON", default_currency="HKD")
        p1 = Person(canonical_name="Alice")
        db.add_all([client_row, p1])
        db.flush()

        inv_pdf = _make_pdf(tmp_path / "inv.pdf", num_pages=1)
        ts_pdf = _make_pdf(tmp_path / "ts.pdf", num_pages=2)
        po_pdf = _make_pdf(tmp_path / "po.pdf", num_pages=3)

        f_ts = _reg_file(db, ts_pdf, "timesheet", 1)
        f_po = _reg_file(db, po_pdf, "po", 2)

        inv = Invoice(
            invoice_number="ASW-E2E-1",
            client_id=client_row.id,
            billing_month=date(2026, 11, 1),
            status="prepared",
            currency="HKD",
            total_amount=Decimal("1000"),
            pdf_path=str(inv_pdf),
        )
        db.add(inv)
        db.flush()
        db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("1000")))
        db.add(Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts.id))
        po = PODocument(po_number="PO-E2E", client_id=client_row.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
        db.add(po)
        db.flush()
        db.add(POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)))
        db.commit()

        api_client = TestClient(app)
        dl = api_client.get(f"/api/invoices/{inv.id}/pdf?download=true")
        assert dl.status_code == 200
        assert dl.headers["content-type"] == "application/pdf"
        reader = PdfReader(BytesIO(dl.content))
        assert len(reader.pages) == 6
    finally:
        app.dependency_overrides.clear()
