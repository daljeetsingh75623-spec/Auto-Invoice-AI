from pathlib import Path

import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.template_manager import scan_templates_folder


def _make_template(path: Path, sheet_name: str) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    wb.save(path)


def test_scan_templates_folder_all_three_and_warnings(tmp_path: Path):
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, future=True)

    tdir = tmp_path / "templates"
    tdir.mkdir(parents=True)
    _make_template(tdir / "t1.xlsx", "HPH")
    _make_template(tdir / "t2.xlsx", "DFI")
    _make_template(tdir / "t3.xlsx", "AS Watson")

    with Session() as db:
        res = scan_templates_folder(db, templates_dir=tdir)
        assert len(res.templates) == 3
        assert res.missing_types == []
        assert res.duplicates == []
        assert res.errors == []

        # Add unsupported file and duplicate HPH
        (tdir / "notes.txt").write_text("bad")
        _make_template(tdir / "t1_dup.xlsx", "HPH")
        res2 = scan_templates_folder(db, templates_dir=tdir)
        assert "HPH" in res2.duplicates
        assert any("Unsupported" in e["error"] for e in res2.errors)
