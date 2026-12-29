from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.email_service import build_email_preview, send_invoice_email
from backend.app.models import Client, Invoice


def _setup_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_send_requires_approved_and_blocks_double_send():
    db = _setup_db()
    client = Client(name="A.S. WATSON", default_currency="HKD")
    db.add(client)
    db.flush()

    inv = Invoice(
        invoice_number="ASW-SEND-1",
        client_id=client.id,
        billing_month=date(2026, 11, 1),
        status="draft",
        currency="HKD",
        total_amount=Decimal("50000"),
        pdf_path="data/invoice_packs/2026-11/ASW-SEND-1.pdf",
    )
    db.add(inv)
    db.commit()

    # Draft cannot be sent
    with pytest.raises(ValueError, match="Only approved invoices"):
        send_invoice_email(db, inv.id, sender=lambda p: True)

    # Approve -> Send succeeds with fake sender
    inv.status = "approved"
    db.commit()

    sent_payloads = []
    def fake_sender(payload):
        sent_payloads.append(payload)
        return True

    res = send_invoice_email(db, inv.id, sender=fake_sender)
    assert res["sent"] is True
    assert res["status"] == "sent"
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["to"] == ["ap@aswatson.example.com"]

    # Double send is blocked
    with pytest.raises(ValueError, match="already sent"):
        send_invoice_email(db, inv.id, sender=fake_sender)


def test_email_disabled_does_not_mark_sent(monkeypatch):
    monkeypatch.setenv("EMAIL_ENABLED", "false")
    db = _setup_db()
    client = Client(name="A.S. WATSON", default_currency="HKD")
    db.add(client)
    db.flush()

    inv = Invoice(
        invoice_number="ASW-DISABLED-1",
        client_id=client.id,
        billing_month=date(2026, 11, 1),
        status="approved",
        currency="HKD",
        total_amount=Decimal("50000"),
        pdf_path="data/invoice_packs/2026-11/ASW-DISABLED-1.pdf",
    )
    db.add(inv)
    db.commit()

    preview = build_email_preview(db, inv.id)
    assert preview["email_enabled"] is False
    res = send_invoice_email(db, inv.id)
    assert res["sent"] is False
    assert inv.status == "approved"
