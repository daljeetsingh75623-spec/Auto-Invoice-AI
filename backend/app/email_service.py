import os
from datetime import datetime
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from .models import Client, Invoice

# Per-client recipient settings (never sourced from documents or chat text)
CLIENT_RECIPIENTS: dict[str, dict[str, list[str]]] = {
    "A.S. WATSON": {"to": ["ap@aswatson.example.com"], "cc": ["finance@outworx.example.com"]},
    "Hutchison Ports": {"to": ["ap@hph.example.com"], "cc": ["finance@outworx.example.com"]},
    "DFI Retail Group": {"to": ["ap@dfi.example.com"], "cc": ["finance@outworx.example.com"]},
}


def is_email_enabled() -> bool:
    return os.getenv("EMAIL_ENABLED", "false").strip().lower() == "true"


def build_email_preview(db: Session, invoice_id: int) -> dict[str, Any]:
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")
    client = db.query(Client).filter(Client.id == inv.client_id).first()
    client_name = client.name if client else "Unknown"
    recipients = CLIENT_RECIPIENTS.get(client_name, {"to": [], "cc": []})
    period = inv.billing_month.strftime("%Y-%m")
    return {
        "invoice_id": inv.id,
        "invoice_number": inv.invoice_number,
        "status": inv.status,
        "to": recipients["to"],
        "cc": recipients["cc"],
        "subject": f"Invoice {inv.invoice_number} - {client_name} ({period})",
        "body": f"Please find attached invoice {inv.invoice_number} for {period}.",
        "attachment_path": inv.pdf_path,
        "email_enabled": is_email_enabled(),
    }


def send_invoice_email(
    db: Session,
    invoice_id: int,
    sender: Optional[Callable[[dict[str, Any]], bool]] = None,
) -> dict[str, Any]:
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")
    if inv.status == "sent":
        raise ValueError(f"Invoice {inv.invoice_number} was already sent")
    if inv.status != "approved":
        raise ValueError(f"Only approved invoices can be sent (current status: {inv.status})")

    preview = build_email_preview(db, invoice_id)
    if not is_email_enabled() and sender is None:
        return {"sent": False, "email_enabled": False, "preview": preview}

    if sender is None:
        raise RuntimeError("SMTP/Graph sender is not configured")

    ok = sender(preview)
    if not ok:
        raise RuntimeError("Email sender failed")

    inv.status = "sent"
    inv.sent_at = datetime.utcnow()
    db.commit()
    return {"sent": True, "email_enabled": True, "status": inv.status, "preview": preview}
