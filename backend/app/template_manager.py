from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import openpyxl
from sqlalchemy.orm import Session

from .ingestion import get_inbox_dir, sha256_file
from .models import InvoiceTemplate

EXPECTED_TYPES = ("HPH", "DFI", "ASW")
SUPPORTED_TEMPLATE_EXTS = {".xls", ".xlsx", ".xlsm"}


@dataclass
class TemplateScanResult:
    templates: list[dict[str, Any]] = field(default_factory=list)
    missing_types: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)


def _detect_template_type(path: Path) -> tuple[Optional[str], list[str]]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets = wb.sheetnames
    wb.close()
    norm_sheets = {s.strip().lower(): s for s in sheets}
    if "hph" in norm_sheets:
        return "HPH", sheets
    if "dfi" in norm_sheets:
        return "DFI", sheets
    if "as watson" in norm_sheets or "asw" in norm_sheets:
        return "ASW", sheets
    return None, sheets


def scan_templates_folder(db: Session, templates_dir: Optional[Path] = None) -> TemplateScanResult:
    tdir = templates_dir or (get_inbox_dir() / "templates")
    tdir.mkdir(parents=True, exist_ok=True)

    res = TemplateScanResult()
    found_by_type: dict[str, list[Path]] = {t: [] for t in EXPECTED_TYPES}

    for p in sorted(tdir.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext not in SUPPORTED_TEMPLATE_EXTS:
            res.errors.append({"file": p.name, "error": f"Unsupported template format: {ext}"})
            continue
        try:
            ttype, sheets = _detect_template_type(p)
        except Exception as exc:
            res.errors.append({"file": p.name, "error": f"Cannot inspect template: {exc}"})
            continue

        if ttype is None:
            res.errors.append({"file": p.name, "error": f"Could not identify template type (HPH/DFI/ASW) from sheets {sheets}"})
            continue

        found_by_type[ttype].append(p)
        file_hash = sha256_file(p)
        tpl_name = f"{ttype}:{p.name}:{file_hash[:8]}"
        existing = db.query(InvoiceTemplate).filter(InvoiceTemplate.name == tpl_name).first()
        if not existing:
            existing = InvoiceTemplate(
                name=tpl_name,
                file_path=str(p),
                numbering_format=ttype,
                fy_reset_april=(True if ttype == "ASW" else None),
            )
            db.add(existing)
            db.flush()

        res.templates.append({
            "id": existing.id,
            "template_type": ttype,
            "filename": p.name,
            "format": ext.lstrip("."),
            "sheets": sheets,
            "status": "Valid",
            "file_path": str(p),
        })

    for t in EXPECTED_TYPES:
        if len(found_by_type[t]) == 0:
            res.missing_types.append(t)
        elif len(found_by_type[t]) > 1:
            res.duplicates.append(t)

    db.commit()
    return res
