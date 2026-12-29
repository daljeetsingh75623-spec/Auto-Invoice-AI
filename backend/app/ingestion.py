from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
import hashlib
import mimetypes
import os
from pathlib import Path
import re
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from .employee_service import sync_employees_from_billing_status
from .importer import import_workbook
from .models import BillingStatusImport, BillingStatusRow, IngestedFile, Timesheet

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB

ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "timesheet": {".xlsx", ".xlsm", ".xls", ".pdf"},
    "billing_status": {".xlsx", ".xlsm"},
    "po": {".pdf", ".xlsx", ".xlsm", ".xls"},
}

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def get_data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "data"))


def get_inbox_dir() -> Path:
    return Path(os.getenv("INBOX_DIR", str(get_data_dir() / "inbox")))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_upload_params(
    category: str,
    filename: str,
    content: bytes,
    billing_period: Optional[str] = None,
) -> tuple[str, Optional[str]]:
    if category not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported category: {category!r}")

    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"Invalid filename: {filename!r}")
    safe_name = Path(filename).name
    if not safe_name or safe_name.startswith("."):
        raise ValueError(f"Invalid filename: {filename!r}")

    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS[category]:
        raise ValueError(f"Unsupported file format {ext!r} for category {category!r}")

    if not content:
        raise ValueError("Uploaded file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File exceeds maximum size of {MAX_UPLOAD_BYTES} bytes")

    if category in ("timesheet", "billing_status"):
        if not billing_period or not PERIOD_RE.match(billing_period):
            raise ValueError(f"billing_period (YYYY-MM) is required for {category!r}")
    elif billing_period is not None and not PERIOD_RE.match(billing_period):
        raise ValueError(f"Invalid billing_period format: {billing_period!r}")

    return safe_name, billing_period


def save_uploaded_file(
    category: str,
    filename: str,
    content: bytes,
    billing_period: Optional[str] = None,
    inbox_dir: Optional[Path] = None,
) -> Path:
    safe_name, period = validate_upload_params(category, filename, content, billing_period)
    base = inbox_dir or get_inbox_dir()

    if category == "timesheet":
        target_dir = base / "timesheets" / period  # type: ignore[operator]
    elif category == "billing_status":
        target_dir = base / "billing_status" / period  # type: ignore[operator]
    else:
        target_dir = base / "po"

    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / safe_name

    # Never silently overwrite an existing file with different content
    if target_path.exists():
        if sha256_bytes(content) == sha256_file(target_path):
            return target_path
        stem = target_path.stem
        suffix = target_path.suffix
        counter = 2
        while (target_dir / f"{stem}_v{counter}{suffix}").exists():
            counter += 1
        target_path = target_dir / f"{stem}_v{counter}{suffix}"

    target_path.write_bytes(content)
    return target_path


@dataclass
class ScanResult:
    scanned_files: int = 0
    skipped_duplicates: int = 0
    imported: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


class IngestionProvider(ABC):
    """Interface for document ingestion (folder-based now, email-based later)."""

    @abstractmethod
    def scan(self, db: Session) -> ScanResult:
        ...


def _diff_billing_imports(db: Session, old_import_id: int, new_import_id: int) -> dict[str, Any]:
    old_rows = {
        (r.client_id, r.raw_name): r
        for r in db.query(BillingStatusRow).filter(BillingStatusRow.import_id == old_import_id).all()
    }
    new_rows = {
        (r.client_id, r.raw_name): r
        for r in db.query(BillingStatusRow).filter(BillingStatusRow.import_id == new_import_id).all()
    }
    added = [k[1] for k in new_rows.keys() - old_rows.keys()]
    removed = [k[1] for k in old_rows.keys() - new_rows.keys()]
    changed = []
    for k in old_rows.keys() & new_rows.keys():
        o, n = old_rows[k], new_rows[k]
        diffs = {}
        for attr in ("bill_rate", "currency", "invoice_number", "raw_instruction_text", "actual_invoicing", "comments"):
            ov, nv = getattr(o, attr), getattr(n, attr)
            if ov != nv:
                diffs[attr] = {"old": str(ov), "new": str(nv)}
        if diffs:
            changed.append({"name": k[1], "changes": diffs})
    return {"added": added, "removed": removed, "changed": changed}


class FolderIngestionProvider(IngestionProvider):
    """Scans configurable inbox folders without moving or deleting source files."""

    def __init__(self, inbox_dir: Optional[Path] = None, data_dir: Optional[Path] = None):
        self.data_dir = data_dir or get_data_dir()
        self.inbox_dir = inbox_dir or get_inbox_dir()

    def ensure_directories(self) -> None:
        for d in (
            self.inbox_dir / "timesheets",
            self.inbox_dir / "billing_status",
            self.inbox_dir / "po",
            self.data_dir / "processed",
            self.data_dir / "failed",
            self.data_dir / "generated_invoices",
        ):
            d.mkdir(parents=True, exist_ok=True)

    def _next_version(self, db: Session, category: str, billing_period: Optional[str], filename: str) -> int:
        max_ver = (
            db.query(func.max(IngestedFile.version))
            .filter(
                IngestedFile.category == category,
                IngestedFile.billing_period == billing_period,
                IngestedFile.filename == filename,
            )
            .scalar()
        )
        return (max_ver or 0) + 1

    def scan(self, db: Session) -> ScanResult:
        result = ScanResult()
        self.ensure_directories()

        timesheets_dir = self.inbox_dir / "timesheets"
        billing_dir = self.inbox_dir / "billing_status"
        po_dir = self.inbox_dir / "po"

        # 1. Timesheets: data/inbox/timesheets/YYYY-MM/* or direct files
        if timesheets_dir.exists():
            for month_dir in sorted(timesheets_dir.iterdir()):
                if month_dir.is_file():
                    target_period = "2026-11"
                    target_month = date.fromisoformat(f"{target_period}-01")
                    self._ingest_timesheet(db, month_dir, target_period, target_month, result)
                    continue
                if not month_dir.is_dir():
                    continue
                if not PERIOD_RE.match(month_dir.name):
                    result.errors.append({"path": str(month_dir), "error": f"Invalid YYYY-MM folder name: {month_dir.name}"})
                    continue
                billing_month = date.fromisoformat(f"{month_dir.name}-01")
                for file_path in sorted(month_dir.iterdir()):
                    if file_path.is_file():
                        self._ingest_timesheet(db, file_path, month_dir.name, billing_month, result)

        # 2. Billing status: data/inbox/billing_status/YYYY-MM/*
        if billing_dir.exists():
            for month_dir in sorted(billing_dir.iterdir()):
                if not month_dir.is_dir():
                    continue
                if not PERIOD_RE.match(month_dir.name):
                    result.errors.append({"path": str(month_dir), "error": f"Invalid YYYY-MM folder name: {month_dir.name}"})
                    continue
                billing_month = date.fromisoformat(f"{month_dir.name}-01")
                for file_path in sorted(month_dir.iterdir()):
                    if file_path.is_file():
                        self._ingest_billing(db, file_path, month_dir.name, billing_month, result)

        # 3. POs: data/inbox/po/*
        if po_dir.exists():
            for file_path in sorted(po_dir.iterdir()):
                if file_path.is_file():
                    self._ingest_po(db, file_path, result)

        db.commit()
        return result

    def _register_file(
        self,
        db: Session,
        path: Path,
        source_type: str,
        category: str,
        billing_period: Optional[str],
        status: str = "ingested",
        extraction_error: Optional[str] = None,
    ) -> Optional[IngestedFile]:
        file_hash = sha256_file(path)
        if db.query(IngestedFile).filter(IngestedFile.sha256_hash == file_hash).first():
            return None

        mime, _ = mimetypes.guess_type(path.name)
        version = self._next_version(db, category, billing_period, path.name)
        ing = IngestedFile(
            source_type=source_type,
            category=category,
            billing_period=billing_period,
            filename=path.name,
            sha256_hash=file_hash,
            file_size=path.stat().st_size,
            mime_type=mime,
            storage_path=str(path),
            version=version,
            status=status,
            extraction_error=extraction_error,
        )
        db.add(ing)
        db.flush()
        return ing

    def _ingest_timesheet(
        self, db: Session, path: Path, period: str, billing_month: date, result: ScanResult
    ) -> None:
        result.scanned_files += 1
        if path.suffix.lower() not in ALLOWED_EXTENSIONS["timesheet"]:
            result.errors.append({"type": "timesheet", "file": str(path), "error": f"Unsupported format: {path.suffix}"})
            return
        try:
            ing = self._register_file(db, path, "folder_timesheet", "timesheet", period)
            if ing is None:
                result.skipped_duplicates += 1
                return
            ts = Timesheet(
                ingested_file_id=ing.id,
                billing_month=billing_month,
                raw_extracted_json={"folder_month": billing_month.isoformat()},
            )
            db.add(ts)
            result.imported.append({"id": ing.id, "type": "timesheet", "file": path.name, "billing_period": period, "version": ing.version})
        except Exception as exc:
            db.rollback()
            result.errors.append({"type": "timesheet", "file": str(path), "error": str(exc)})

    def _ingest_po(self, db: Session, path: Path, result: ScanResult) -> None:
        result.scanned_files += 1
        if path.suffix.lower() not in ALLOWED_EXTENSIONS["po"]:
            result.errors.append({"type": "po", "file": str(path), "error": f"Unsupported format: {path.suffix}"})
            return
        try:
            ing = self._register_file(db, path, "folder_po", "po", None)
            if ing is None:
                result.skipped_duplicates += 1
                return
            result.imported.append({"id": ing.id, "type": "po", "file": path.name, "version": ing.version})
        except Exception as exc:
            db.rollback()
            result.errors.append({"type": "po", "file": str(path), "error": str(exc)})

    def _ingest_billing(
        self, db: Session, path: Path, period: str, billing_month: date, result: ScanResult
    ) -> None:
        result.scanned_files += 1
        if path.suffix.lower() not in ALLOWED_EXTENSIONS["billing_status"]:
            result.errors.append({"type": "billing_status", "file": str(path), "error": f"Unsupported format: {path.suffix}"})
            return
        try:
            file_hash = sha256_file(path)
            if db.query(IngestedFile).filter(IngestedFile.sha256_hash == file_hash).first():
                result.skipped_duplicates += 1
                return

            prev_ing = (
                db.query(IngestedFile)
                .filter(
                    IngestedFile.filename == path.name,
                    IngestedFile.category == "billing_status",
                    IngestedFile.billing_period == period,
                )
                .order_by(IngestedFile.version.desc())
                .first()
            )
            prev_imp_id = None
            if prev_ing:
                prev_imp = (
                    db.query(BillingStatusImport)
                    .filter(BillingStatusImport.ingested_file_id == prev_ing.id)
                    .order_by(BillingStatusImport.imported_at.desc())
                    .first()
                )
                prev_imp_id = prev_imp.id if prev_imp else None

            res = import_workbook(db, path, billing_month=billing_month)
            emp_sync = sync_employees_from_billing_status(db, path, billing_period=period)
            new_ing = db.query(IngestedFile).filter(IngestedFile.sha256_hash == file_hash).first()
            if new_ing:
                new_ing.category = "billing_status"
                new_ing.billing_period = period
                new_ing.file_size = path.stat().st_size
                new_ing.version = (prev_ing.version + 1) if prev_ing else 1
                db.flush()

            diff = None
            if prev_imp_id and new_ing:
                new_imp = (
                    db.query(BillingStatusImport)
                    .filter(BillingStatusImport.ingested_file_id == new_ing.id)
                    .order_by(BillingStatusImport.imported_at.desc())
                    .first()
                )
                if new_imp:
                    diff = _diff_billing_imports(db, prev_imp_id, new_imp.id)

            result.imported.append({
                "id": new_ing.id if new_ing else None,
                "type": "billing_status",
                "file": path.name,
                "billing_period": period,
                "version": new_ing.version if new_ing else 1,
                "summary": res,
                "diff": diff,
            })
        except Exception as exc:
            db.rollback()
            result.errors.append({"type": "billing_status", "file": str(path), "error": str(exc)})
