from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.ingestion import FolderIngestionProvider, save_uploaded_file, validate_upload_params
from backend.app.main import app, get_db
from backend.app.models import IngestedFile


def _make_xlsx_bytes(rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Nov'26"
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture()
def test_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    data_dir = tmp_path / "data"
    inbox_dir = data_dir / "inbox"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("INBOX_DIR", str(inbox_dir))

    def override_get_db():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    yield client, Session, inbox_dir, data_dir
    app.dependency_overrides.clear()


def test_upload_all_categories_and_list(test_env):
    client, Session, inbox_dir, _ = test_env

    ts_bytes = _make_xlsx_bytes([["Emp ID", "Name"], ["E1", "Alice"]])
    r1 = client.post(
        "/api/documents/upload",
        data={"category": "timesheet", "billing_period": "2026-11"},
        files={"file": ("ts_nov.xlsx", ts_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r1.status_code == 200

    po_bytes = b"%PDF-1.4 synthetic po content"
    r2 = client.post(
        "/api/documents/upload",
        data={"category": "po"},
        files={"file": ("po_123.pdf", po_bytes, "application/pdf")},
    )
    assert r2.status_code == 200

    bs_bytes = _make_xlsx_bytes([
        [],
        ["Emp ID", "Name of Resource", "Bill Rate", "Invoicing Status", "Instructions by Client"],
        ["E1", "Alice", 30000, "INV-1", "ok"],
    ])
    r3 = client.post(
        "/api/documents/upload",
        data={"category": "billing_status", "billing_period": "2026-11"},
        files={"file": ("billing.xlsx", bs_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r3.status_code == 200

    docs = client.get("/api/documents").json()
    assert len(docs) == 3
    categories = {d["category"] for d in docs}
    assert categories == {"timesheet", "po", "billing_status"}

    doc_id = docs[0]["id"]
    detail = client.get(f"/api/documents/{doc_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == doc_id


def test_duplicate_sha256_and_repeated_scans_idempotent(test_env):
    client, Session, inbox_dir, _ = test_env
    po_bytes = b"%PDF-1.4 same po"
    client.post("/api/documents/upload", data={"category": "po"}, files={"file": ("po1.pdf", po_bytes, "application/pdf")})
    res2 = client.post("/api/ingestion/scan").json()
    assert res2["skipped_duplicates"] == 1
    assert res2["imported"] == []

    with Session() as s:
        assert s.query(IngestedFile).count() == 1


def test_modified_file_version_history(test_env):
    client, Session, inbox_dir, _ = test_env
    v1 = _make_xlsx_bytes([["Emp ID", "Name"], ["E1", "Alice"]])
    v2 = _make_xlsx_bytes([["Emp ID", "Name"], ["E1", "Alice"], ["E2", "Bob"]])

    p1 = save_uploaded_file("timesheet", "ts.xlsx", v1, billing_period="2026-11", inbox_dir=inbox_dir)
    p2 = save_uploaded_file("timesheet", "ts.xlsx", v2, billing_period="2026-11", inbox_dir=inbox_dir)
    assert p1.exists() and p2.exists() and p1 != p2

    scan = client.post("/api/ingestion/scan").json()
    assert len(scan["imported"]) == 2


def test_validation_rejects_bad_format_and_path_traversal(test_env):
    client, _, _, _ = test_env
    r_bad_ext = client.post(
        "/api/documents/upload",
        data={"category": "po"},
        files={"file": ("malware.exe", b"mz", "application/octet-stream")},
    )
    assert r_bad_ext.status_code == 400

    with pytest.raises(ValueError):
        validate_upload_params("po", "../secret.pdf", b"%PDF-1.4")


def test_missing_folders_handled_cleanly(tmp_path: Path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, future=True)
    provider = FolderIngestionProvider(inbox_dir=tmp_path / "nonexistent_inbox", data_dir=tmp_path / "nonexistent_data")
    with Session() as s:
        res = provider.scan(s)
        assert res.scanned_files == 0
        assert res.errors == []
