from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Optional


@dataclass(frozen=True)
class SourceReference:
    filename: str
    sheet_or_page: Optional[str] = None
    row_number: Optional[int] = None


@dataclass(frozen=True)
class ParseIssue:
    code: str
    message: str
    severity: str  # "error" | "warning"
    source: SourceReference


@dataclass
class ParseResult:
    records: list[dict[str, Any]] = field(default_factory=list)
    errors: list[ParseIssue] = field(default_factory=list)
    warnings: list[ParseIssue] = field(default_factory=list)


def parse_decimal(val: Any) -> Optional[Decimal]:
    if val is None or str(val).strip() in ("", "-", "N/A"):
        return None
    cleaned = re.sub(r"[^0-9.-]", "", str(val).strip())
    if not cleaned or cleaned in ("-", "."):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_date(val: Any) -> Optional[date]:
    if val is None or str(val).strip() in ("", "-"):
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None
