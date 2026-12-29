from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.main import app, get_db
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


def _make_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    w = PdfWriter()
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
        sha256_hash=f"ha_{category}_{idx}_{path.name}",
        file_size=path.stat().st_size,
        mime_type="application/pdf",
        storage_path=str(path),
        status="parsed",
    )
    db.add(f)
    db.flush()
    return f


def test_approve_syncs_and_blocks_double_approval(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        c = Client(name="A.S. WATSON", default_currency="HKD")
        p1 = Person(canonical_name="Alice")
        db.add_all([c, p1])
        db.flush()

        inv_pdf = _make_pdf(tmp_path / "inv.pdf")
        ts_pdf = _make_pdf(tmp_path / "ts.pdf")
        po_pdf = _make_pdf(tmp_path / "po.pdf")
        f_ts = _reg_file(db, ts_pdf, "timesheet", 1)
        f_po = _reg_file(db, po_pdf, "po", 2)

        inv = Invoice(
            invoice_number="ASW-APP-1",
            client_id=c.id,
            billing_month=date(2026, 11, 1),
            status="prepared",
            currency="HKD",
            total_amount=Decimal("50000"),
            pdf_path=str(inv_pdf),
        )
        db.add(inv)
        db.flush()
        db.add(InvoiceLineCalculation(invoice_id=inv.id, person_id=p1.id, inputs_json={}, computed_amount=Decimal("50000")))
        db.add(Timesheet(person_id=p1.id, billing_month=date(2026, 11, 1), ingested_file_id=f_ts.id))
        po = PODocument(po_number="PO-APP", client_id=c.id, start_date=date(2026, 1, 1), expiry_date=date(2026, 12, 31), ingested_file_id=f_po.id)
        db.add(po)
        db.flush()
        db.add(POPersonLink(po_document_id=po.id, person_id=p1.id, effective_from=date(2026, 1, 1)))
        db.commit()

        api = TestClient(app)

        # Draft appears in /api/invoices (shared by Invoice History and Review & Send)
        listed = api.get("/api/invoices").json()
        assert len(listed) == 1
        assert listed[0]["status"] == "prepared"

        # Approve once succeeds and updates status + approved_at
        res1 = api.post(f"/api/invoices/{inv.id}/approve")
        assert res1.status_code == 200
        assert res1.json()["status"] == "approved"
        assert res1.json()["approved_at"] is not None

        # Shared list reflects Approved immediately
        listed2 = api.get("/api/invoices").json()
        assert listed2[0]["status"] == "approved"

        # Double approval is blocked
        res2 = api.post(f"/api/invoices/{inv.id}/approve")
        assert res2.status_code == 400
        assert "already approved" in res2.json()["detail"]
    finally:
        app.dependency_overrides.clear()
