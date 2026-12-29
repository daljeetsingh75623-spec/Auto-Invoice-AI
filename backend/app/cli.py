import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .db import Base, SessionLocal, engine
from .ingestion import FolderIngestionProvider


def main() -> None:
    parser = argparse.ArgumentParser(description="Contractor Invoicing CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    scan_p = sub.add_parser("scan", help="Scan inbox folders for new files")
    scan_p.add_argument("--inbox", type=Path, default=None, help="Override INBOX_DIR")

    args = parser.parse_args()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if args.command == "scan":
            provider = FolderIngestionProvider(inbox_dir=args.inbox)
            res = provider.scan(db)
            print(json.dumps(asdict(res), indent=2, default=str))
    finally:
        db.close()


if __name__ == "__main__":
    main()
