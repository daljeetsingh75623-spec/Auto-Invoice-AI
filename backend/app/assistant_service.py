import json
import os
import time
import urllib.error
import urllib.request
from datetime import date
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from .invoice_pack import generate_invoice_pack
from .models import (
    Client,
    Invoice,
    InvoiceLineCalculation,
    PODocument,
    POPersonLink,
    Person,
    Timesheet,
)


def find_person(db: Session, name: str, client: Optional[str] = None) -> list[dict[str, Any]]:
    q = db.query(Person).filter(Person.canonical_name.ilike(f"%{name.strip()}%"))
    people = q.all()
    results: list[dict[str, Any]] = []
    for p in people:
        links = db.query(POPersonLink).filter(POPersonLink.person_id == p.id).all()
        client_names: set[str] = set()
        for ln in links:
            po = db.query(PODocument).filter(PODocument.id == ln.po_document_id).first()
            if po:
                c = db.query(Client).filter(Client.id == po.client_id).first()
                if c:
                    client_names.add(c.name)
        if client and not any(client.lower() in cn.lower() for cn in client_names):
            continue
        results.append({
            "person_id": p.id,
            "name": p.canonical_name,
            "clients": sorted(client_names),
        })
    return results


def check_readiness(db: Session, person_id: int, month: str) -> dict[str, Any]:
    billing_month = date.fromisoformat(f"{month}-01")
    person = db.query(Person).filter(Person.id == person_id).first()
    if not person:
        return {"ready": False, "missing": [f"Person {person_id} not found"]}

    missing: list[str] = []
    ts = (
        db.query(Timesheet)
        .filter(Timesheet.person_id == person_id, Timesheet.billing_month == billing_month)
        .first()
    )
    if not ts:
        missing.append(f"Missing timesheet for {person.canonical_name} ({month})")

    links = db.query(POPersonLink).filter(POPersonLink.person_id == person_id).all()
    valid_po = None
    for ln in links:
        po = db.query(PODocument).filter(PODocument.id == ln.po_document_id).first()
        if po and (not po.expiry_date or billing_month <= po.expiry_date.replace(day=1)):
            valid_po = po
            break
    if not valid_po:
        missing.append(f"Missing or expired PO for {person.canonical_name} ({month})")

    return {
        "ready": len(missing) == 0,
        "person_id": person_id,
        "name": person.canonical_name,
        "month": month,
        "missing": missing,
        "leave_days": str(ts.leave_days) if ts and ts.leave_days is not None else "0",
    }


def get_invoice_status(db: Session, person_id: int, month: str) -> Optional[dict[str, Any]]:
    billing_month = date.fromisoformat(f"{month}-01")
    line = (
        db.query(InvoiceLineCalculation)
        .join(Invoice, Invoice.id == InvoiceLineCalculation.invoice_id)
        .filter(InvoiceLineCalculation.person_id == person_id, Invoice.billing_month == billing_month)
        .first()
    )
    if not line:
        return None
    inv = db.query(Invoice).filter(Invoice.id == line.invoice_id).first()
    if not inv:
        return None
    client = db.query(Client).filter(Client.id == inv.client_id).first()
    all_lines = db.query(InvoiceLineCalculation).filter(InvoiceLineCalculation.invoice_id == inv.id).all()
    shared_with = [
        db.query(Person).filter(Person.id == l.person_id).first().canonical_name
        for l in all_lines
        if l.person_id != person_id and db.query(Person).filter(Person.id == l.person_id).first()
    ]
    return {
        "invoice_id": inv.id,
        "invoice_number": inv.invoice_number,
        "client": client.name if client else "Unknown",
        "month": month,
        "status": inv.status,
        "total_amount": str(inv.total_amount),
        "currency": inv.currency,
        "shared_with": shared_with,
        "preview_url": f"/api/invoices/{inv.id}/pdf",
        "download_url": f"/api/invoices/{inv.id}/pdf?download=true",
    }


def generate_invoice(db: Session, person_id: int, month: str) -> dict[str, Any]:
    existing = get_invoice_status(db, person_id, month)
    if not existing:
        return {"created": False, "missing": [f"No prepared invoice calculation found for person_id={person_id} ({month})"]}
    res = generate_invoice_pack(db, existing["invoice_id"])
    if not res["created"]:
        return {"created": False, "missing": res["missing"]}
    existing["created"] = True
    existing["pack_path"] = res["pack_path"]
    return existing


ALLOWED_TOOLS = {"find_person", "check_readiness", "generate_invoice", "get_invoice_status"}


def _call_groq_tool_planner(message: str) -> dict[str, Any]:
    """Call Groq OpenAI-compatible chat completions with tool calling and 429/timeout retries."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured")

    base_url = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")

    tools = [
        {
            "type": "function",
            "function": {
                "name": "find_person",
                "description": "Extract employee name, optional client, and billing month (YYYY-MM) from user request.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "client": {"type": "string"},
                        "month": {"type": "string", "description": "YYYY-MM"},
                    },
                    "required": ["name"],
                },
            },
        }
    ]

    payload = json.dumps({
        "model": model,
        "temperature": 0,
        "tools": tools,
        "tool_choice": "auto",
        "messages": [
            {"role": "system", "content": "Extract person name, client (if any), and billing month (YYYY-MM). Never invent amounts or invoice numbers."},
            {"role": "user", "content": message},
        ],
    }).encode("utf-8")

    for attempt in range(3):
        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "InvoiceFinal4/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            msg = body["choices"][0]["message"]
            tool_calls = msg.get("tool_calls") or []
            if tool_calls:
                fn = tool_calls[0]["function"]
                if fn["name"] not in ALLOWED_TOOLS:
                    raise ValueError(f"Unknown tool: {fn['name']}")
                return json.loads(fn["arguments"])
            return {}
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise
        except TimeoutError:
            if attempt < 2:
                time.sleep(1.0)
                continue
            raise
    return {}


def run_assistant_chat(
    db: Session,
    message: str,
    confirm: bool = False,
    llm_tool_planner: Optional[Callable[[str], dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Orchestrate assistant invoice generation using tool calls without exposing sensitive data."""
    planner = llm_tool_planner or _call_groq_tool_planner
    plan = planner(message)
    name = plan.get("name")
    client = plan.get("client")
    month = plan.get("month")

    if not month:
        return {"type": "clarification", "message": "Which billing month (YYYY-MM) would you like to generate the invoice for?"}
    if not name:
        return {"type": "clarification", "message": "Which employee would you like to generate the invoice for?"}

    matches = find_person(db, name=name, client=client)
    if len(matches) == 0:
        return {"type": "blocked", "message": f"No employee found matching '{name}'.", "missing": [f"Employee '{name}'"]}
    if len(matches) > 1:
        names = ", ".join(m["name"] for m in matches)
        return {"type": "clarification", "message": f"Multiple employees match '{name}': {names}. Which one did you mean?"}

    person_id = matches[0]["person_id"]
    existing = get_invoice_status(db, person_id, month)
    if existing and existing["status"] in ("approved", "finalized"):
        return {"type": "generated", "message": f"Invoice {existing['invoice_number']} already exists.", "invoice": existing}

    readiness = check_readiness(db, person_id, month)
    if not readiness["ready"]:
        return {"type": "blocked", "message": "Cannot generate invoice due to missing documents.", "missing": readiness["missing"]}

    if not confirm:
        return {
            "type": "preview",
            "message": "Ready to generate. Please confirm.",
            "preview": {
                "person": readiness["name"],
                "client": existing["client"] if existing else (matches[0]["clients"][0] if matches[0]["clients"] else "Unknown"),
                "month": month,
                "leave_days": readiness["leave_days"],
                "amount": f"{existing['currency']} {existing['total_amount']}" if existing else "Pending",
                "invoice_number": existing["invoice_number"] if existing else "Pending",
                "shared_with": existing["shared_with"] if existing else [],
            },
        }

    gen = generate_invoice(db, person_id, month)
    if not gen.get("created"):
        return {"type": "blocked", "message": "Cannot generate invoice.", "missing": gen.get("missing", [])}

    msg = f"Generated {gen['invoice_number']}."
    if gen.get("shared_with"):
        msg += f" Shared invoice with: {', '.join(gen['shared_with'])}."
    return {"type": "generated", "message": msg, "invoice": gen}
