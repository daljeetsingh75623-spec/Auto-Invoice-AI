# -*- coding: utf-8 -*-
"""
Step 2 - Create invoices from master data  (HPH, AS Watson, DFI ...).

For every row in the master file:
  1. finds the last invoice number of that Invoice Type in Invoice_number.xlsx and makes the next one
  2. fills the invoice template (company, address, PO, date, invoice #, period, rate, leave / overtime, total)
  3. saves Excel + PDF in the "Final Invoice" folder
  4. writes the new invoice (with today's date) back into Invoice_number.xlsx

Run with:  2_generate_invoice.bat      (or:  python 2_main.py [--force] [--date YYYY-MM-DD])
"""
import argparse
import calendar
import datetime as dt
import math
import os
import re
import shutil
import subprocess
import sys
from copy import copy
from pathlib import Path

import openpyxl
from openpyxl.styles import Border, Side
from openpyxl.utils.cell import coordinate_from_string
from openpyxl.worksheet.properties import PageSetupProperties

import config as C

BASE = Path(__file__).resolve().parent
os.chdir(BASE)

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
NUM_WORDS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
             "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
             "Eighteen", "Nineteen", "Twenty", "Twenty One", "Twenty Two", "Twenty Three",
             "Twenty Four", "Twenty Five", "Twenty Six", "Twenty Seven", "Twenty Eight",
             "Twenty Nine", "Thirty", "Thirty One"]


# --------------------------------------------------------------------------- helpers
def norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def clean(s):
    if isinstance(s, float) and s == int(s):
        s = int(s)
    return re.sub(r"\s+", " ", str(s if s is not None else "")).strip()


def fmt_num(x):
    x = float(x)
    return str(int(x)) if x == int(x) else ("%f" % x).rstrip("0").rstrip(".")


def fiscal_year(d):
    y = d.year if d.month >= 4 else d.year - 1
    return "%d-%02d" % (y, (y + 1) % 100)


def month_no(text):
    t = norm(text)[:3]
    for i, m in enumerate(MONTHS, 1):
        if m[:3].lower() == t and norm(text) in (m.lower(), m[:3].lower(), m[:4].lower()):
            return i
    raise ValueError("Cannot read month from %r" % (text,))


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|]+', "-", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def long_date(d):                                       # October 5, 2026
    return "%s %d, %d" % (MONTHS[d.month - 1], d.day, d.year)


def slash_date(d):                                      # 01/November/2026
    return "%02d/%s/%d" % (d.day, MONTHS[d.month - 1], d.year)


def type_cfg(type_name):
    for k, v in C.INVOICE_TYPES.items():
        if norm(k) == norm(type_name):
            return k, v
    raise KeyError("Invoice Type '%s' is not set up in config.py (INVOICE_TYPES)" % clean(type_name))


def find_sheet(wb, name):
    for ws in wb.worksheets:
        if norm(ws.title) == norm(name):
            return ws
    raise KeyError("Sheet '%s' not found" % clean(name))


def parse_date(v):
    """datetime, or text dd/mm/yyyy (mm/dd/yyyy if dd/mm is impossible) -> date, else None"""
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    m = re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\s*$", str(v or ""))
    if not m:
        return None
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    for d, mo in ((a, b), (b, a)):
        try:
            return dt.date(y, mo, d)
        except ValueError:
            pass
    return None


_SEP = r"\s*(?:to|through|thru|till|until|-|–|—)?\s*"
_MD = r"([A-Za-z]{3,9})\.?\s*(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(\d{4})?"      # Nov 07,2026 | Nov 16 2026 | Nov 7
_DM = r"(\d{1,2})(?:st|nd|rd|th)?\s*([A-Za-z]{3,9})\.?\s*,?\s*(\d{4})?"      # 7 Nov 2026 | 7 oct


def parse_period_text(text):
    """'Nov 07,2026 to Dec 06, 2026' | 'Nov 16 2026 through Dec 15 2026' | '7 oct to 6 nov' ...
       -> ((day, month, year|None), (day, month, year|None))  or None"""
    t = text.strip()
    for rx, order in ((_MD, "md"), (_DM, "dm")):
        m = re.match(r"^" + rx + _SEP + rx + r"$", t, re.I)
        if not m:
            continue
        g = m.groups()
        out = []
        for a, b, y in (g[0:3], g[3:6]):
            day, mon = (int(b), a) if order == "md" else (int(a), b)
            try:
                mn = month_no(mon)
            except ValueError:
                out = None
                break
            out.append((day, mn, int(y) if y else None))
        if out:
            return tuple(out)
    return None


def parse_service_month(value, year):
    """Month column -> dict(month, year, start, end, is_period)
       accepts: a date (1-Nov-2026) | 'nov' / 'November' | a period like '7 oct to 6 nov'"""
    if isinstance(value, (dt.datetime, dt.date)):
        y = year or value.year
        m = value.month
        return dict(month=m, year=y, start=dt.date(y, m, 1), end=dt.date(y, m, calendar.monthrange(y, m)[1]),
                    is_period=False)
    text = clean(value)
    per = parse_period_text(text)
    if per:
        (d1, m1, y1), (d2, m2, y2) = per
        if y1 is None and y2 is None:
            if not year:
                raise ValueError("Year is empty")
            y2 = year                                   # Year column = year of the END of the period
            y1 = y2 - 1 if m1 > m2 else y2
        elif y2 is None:
            y2 = y1 + 1 if m2 < m1 else y1
        elif y1 is None:
            y1 = y2 - 1 if m1 > m2 else y2
        try:
            return dict(month=m2, year=y2, start=dt.date(y1, m1, d1), end=dt.date(y2, m2, d2), is_period=True)
        except ValueError:
            raise ValueError("Invalid date in period %r" % text)
    m = month_no(text)
    if not year:
        raise ValueError("Year is empty")
    return dict(month=m, year=year, start=dt.date(year, m, 1),
                end=dt.date(year, m, calendar.monthrange(year, m)[1]), is_period=False)


def wrap_address(text, limit):
    """Alt+Enter lines are kept; long lines are cut after a comma (else at a space)."""
    out = []
    for part in str(text or "").replace("\r", "").split("\n"):
        part = clean(part)
        while len(part) > limit:
            cut = part.rfind(",", 0, limit)
            if cut >= limit * 0.4:
                cut += 1
            else:
                cut = part.rfind(" ", 0, limit)
                if cut <= 0:
                    cut = limit
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


# --------------------------------------------------------------------------- master
def read_master(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[C.MASTER_SHEET] if C.MASTER_SHEET else wb.worksheets[0]
    head = {norm(c.value): i for i, c in enumerate(ws[1]) if c.value is not None}

    def col(*names, required=True):
        for n in names:
            if n in head:
                return head[n]
        if required:
            raise KeyError("Master file: column '%s' not found. Columns found: %s" % (names[0], ", ".join(head)))
        return None

    ix = dict(emp=col("emp id"), itype=col("invoice type"), company=col("company name"),
              name=col("name of resource"), desig=col("designation"), loc=col("location"),
              kind=col("type"), month=col("month"), year=col("year"), unit=col("monthly unit"),
              rate=col("rate"), leave=col("no. of leave", "no of leave", "leave"),
              ot=col("over time", "overtime", required=False),
              po_no=col("po number", "po no", "po #", required=False),
              po_date=col("po date", required=False),
              group=col("invoice group", "group", required=False))
    rows, errors, bad_groups = [], [], set()
    for r in range(2, ws.max_row + 1):
        v = {k: (ws.cell(r, i + 1).value if i is not None else None) for k, i in ix.items()}
        if all(v[k] in (None, "") for k in ("emp", "name", "itype")):
            continue                                    # empty line
        try:
            if v["itype"] in (None, ""):
                raise ValueError("Invoice Type is empty")
            if v["company"] in (None, ""):
                raise ValueError("company name is empty")
            if v["loc"] in (None, ""):
                raise ValueError("Location is empty")
            if v["rate"] in (None, ""):
                raise ValueError("Rate is empty")
            if v["unit"] in (None, ""):
                raise ValueError("Monthly Unit is empty")
            year = int(v["year"]) if v["year"] not in (None, "") else None
            sm = parse_service_month(v["month"], year)
            unit = float(v["unit"])
            if unit <= 0:
                raise ValueError("Monthly Unit must be > 0")
            po_date = parse_date(v["po_date"])
            rows.append(dict(row=r, emp=v["emp"], itype=clean(v["itype"]), company=clean(v["company"]),
                             name=clean(v["name"]), desig=clean(v["desig"]), loc=str(v["loc"]).strip(),
                             kind=clean(v["kind"]), sm=sm, month=sm["month"], year=sm["year"],
                             rate=float(v["rate"]), unit=unit, leave=float(v["leave"] or 0),
                             ot=clean(v["ot"]), po_no=clean(v["po_no"]),
                             po_date=po_date, po_date_raw=clean(v["po_date"]),
                             group=clean(v["group"])))
        except Exception as e:                          # noqa
            errors.append("Master row %d (%s): %s" % (r, clean(v["name"]), e))
            if clean(v["group"]):                       # the rest of its group must not be invoiced without it
                bad_groups.add((norm(v["itype"]), norm(v["group"])))
    return rows, errors, bad_groups


def make_groups(rows, bad_groups):
    """Rows with the same Invoice Type + Invoice Group number -> ONE invoice. Blank group -> own invoice."""
    groups, index, errors = [], {}, []
    for rec in rows:
        if not rec["group"]:
            groups.append([rec])
            continue
        key = (norm(rec["itype"]), norm(rec["group"]))
        if key not in index:
            index[key] = []
            groups.append(index[key])
        index[key].append(rec)
    ok = []
    for grp in groups:
        f = grp[0]
        if f["group"]:
            key = (norm(f["itype"]), norm(f["group"]))
            if key in bad_groups:
                errors.append("Group %s (%s): one of its master rows has an error (see above) - the whole group "
                              "was skipped so nobody is left out of the invoice" % (f["group"], f["itype"]))
                continue
            bad = [r["row"] for r in grp[1:]
                   if norm(r["company"]) != norm(f["company"]) or r["po_no"] != f["po_no"]
                   or (r["po_date"], r["po_date_raw"]) != (f["po_date"], f["po_date_raw"])]
            if bad:
                errors.append("Group %s (%s): master row(s) %s have a different company / PO number / PO date "
                              "than row %d - group skipped" % (f["group"], f["itype"], bad, f["row"]))
                continue
        ok.append(grp)
    return ok, errors


# --------------------------------------------------------------------------- invoice register
class InvoiceLog:
    def __init__(self, path):
        self.path = Path(path)
        self.wb = openpyxl.load_workbook(self.path)
        self.cols = {}
        for ws in self.wb.worksheets:
            h = {}
            for c in ws[1]:
                t = norm(c.value)
                if "emp" in t:
                    h["emp"] = c.column
                elif "name" in t:
                    h["name"] = c.column
                elif "design" in t:
                    h["desig"] = c.column
                elif "location" in t:
                    h["loc"] = c.column
                elif t.startswith("month"):
                    h["month"] = c.column
                elif t.startswith("year"):
                    h["year"] = c.column
                elif t.startswith("date"):
                    h["date"] = c.column
                elif "number" in t or "invoice" in t or "inoive" in t:
                    h["inv"] = c.column
            missing = {"emp", "name", "desig", "loc", "month", "year", "date", "inv"} - set(h)
            if missing:
                raise KeyError("Sheet '%s' in %s: missing columns %s" % (ws.title, self.path.name, sorted(missing)))
            self.cols[ws.title] = h

    def sheet(self, client):
        try:
            return find_sheet(self.wb, client)
        except KeyError:
            raise KeyError("%s has no sheet '%s' - add it (same columns as the other sheets) with the last "
                           "invoice number in it" % (self.path.name, client))

    def last_row(self, ws):
        inv = self.cols[ws.title]["inv"]
        for r in range(ws.max_row, 1, -1):
            if ws.cell(r, inv).value not in (None, ""):
                return r
        return 1

    def already_invoiced(self, client, rec):
        ws = self.sheet(client)
        h = self.cols[ws.title]
        for r in range(2, ws.max_row + 1):
            if ws.cell(r, h["inv"]).value in (None, ""):
                continue
            try:
                same = (clean(ws.cell(r, h["emp"]).value) == clean(rec["emp"])
                        and int(ws.cell(r, h["year"]).value) == rec["year"]
                        and month_no(clean(ws.cell(r, h["month"]).value)) == rec["month"])
            except Exception:                           # noqa
                continue
            if same:
                return clean(ws.cell(r, h["inv"]).value)
        return None

    def next_number(self, client, today):
        ws = self.sheet(client)
        r = self.last_row(ws)
        if r == 1:
            raise ValueError("sheet '%s' in %s has no previous invoice number - type the last invoice "
                             "number there first" % (ws.title.strip(), self.path.name))
        last = clean(ws.cell(r, self.cols[ws.title]["inv"]).value)
        m = re.match(r"^(?P<pre>.*?)(?P<fy>\d{4}-\d{2})(?P<sep>\D*)(?P<n>\d+)$", last)
        if not m:
            raise ValueError("cannot read last invoice number '%s' (expected like ABC2026-27_14)" % last)
        fy = fiscal_year(today)
        n = int(m.group("n")) + 1 if m.group("fy") == fy else 1   # counter restarts in a new financial year
        return "%s%s%s%d" % (m.group("pre"), fy, m.group("sep"), n)

    def append(self, client, rec, inv_no, today):
        ws = self.sheet(client)
        h = self.cols[ws.title]
        last = self.last_row(ws)
        r = last + 1
        for c in range(1, ws.max_column + 1):           # copy look of the previous row
            ws.cell(r, c)._style = copy(ws.cell(last, c)._style)
        prev = clean(ws.cell(last, h["month"]).value)   # same month style as the previous row (AUG / November)
        mname = MONTHS[rec["month"] - 1]
        mtext = mname if len(prev) > 4 else (mname[:3].upper() if prev.isupper() else mname[:3])
        ws.cell(r, h["emp"]).value = rec["emp"]
        ws.cell(r, h["name"]).value = rec["name"]
        ws.cell(r, h["desig"]).value = rec["desig"]
        ws.cell(r, h["loc"]).value = rec["loc"]
        ws.cell(r, h["month"]).value = mtext
        ws.cell(r, h["year"]).value = rec["year"]
        ws.cell(r, h["date"]).value = dt.datetime(today.year, today.month, today.day)
        ws.cell(r, h["date"]).number_format = "dd/mm/yyyy"
        ws.cell(r, h["inv"]).value = inv_no

    def save(self):
        self.wb.save(self.path)


# --------------------------------------------------------------------------- calculations
def leave_info(rec):
    """-> (n, divisor, amount, text) or None"""
    n = rec["leave"]
    if not n:
        return None
    div = rec["unit"] if C.LEAVE_DIVISOR == "master" else float(C.LEAVE_DIVISOR)
    amount = round(rec["rate"] * n / div + 1e-9, 2)
    words = NUM_WORDS[int(n)] if n == int(n) and 0 <= n <= 31 else fmt_num(n)
    text = "Less:- %s %s leave(%s*%s/%s= %s)" % (
        words, "Day" if n <= 1 else "Days", fmt_num(rec["rate"]), fmt_num(n), fmt_num(div),
        "{:,.2f}".format(amount))
    return n, div, amount, text


def overtime_info(rec):
    """master 'Over time' like '26_13.92' -> (hours, amount, text) or None"""
    raw = rec["ot"]
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*$", raw)
    if not m:
        raise ValueError("cannot read overtime hours from %r (expected like 26_13.92)" % raw)
    hours = float(m.group(1))
    amount = round(rec["rate"] * hours / C.OVERTIME_HOURS_PER_MONTH + 1e-9, 2)
    text = "Overtime for the month of %s'%s Hours" % (MONTHS[rec["month"] - 1], raw)
    return hours, amount, text


def description_text(tcfg, rec):
    sm = rec["sm"]
    month = MONTHS[sm["month"] - 1]
    if sm["is_period"] and tcfg.get("period_text"):
        return tcfg["period_text"].format(start=long_date(sm["start"]), end=long_date(sm["end"]))
    return tcfg["month_text"].format(month=month, year=sm["year"])


def item_text(tcfg, rec):
    t = tcfg["item_text"].format(designation=rec["desig"], name=rec["name"],
                                 **{"from": slash_date(rec["sm"]["start"]), "to": slash_date(rec["sm"]["end"])})
    return t[3:] if not rec["desig"] and t.startswith(" - ") else t


# --------------------------------------------------------------------------- build excel
def _ref(ref):
    col, row = coordinate_from_string(ref)
    return col, row


def _snap(c):
    return dict(font=copy(c.font), alignment=copy(c.alignment), number_format=c.number_format)


def _apply(c, snap):
    c.font = copy(snap["font"])
    c.alignment = copy(snap["alignment"])
    c.number_format = snap["number_format"]


def build_invoice(recs, client, tcfg, inv_no, today, out_xlsx):
    """One invoice for one or more people (recs). Every person gets a block of lines."""
    wb = openpyxl.load_workbook(tcfg["template_file"])
    ws = find_sheet(wb, tcfg["template_sheet"])
    for other in list(wb.worksheets):
        if other is not ws:
            wb.remove(other)
    L = tcfg["cells"]
    notes = []
    head = recs[0]

    # the templates hold ~45 stacked copies of the logo - keep one visible copy
    vis = [im for im in ws._images
           if getattr(im.anchor, "to", None) is not None and im.anchor.to.row != im.anchor._from.row]
    ws._images = (vis or ws._images)[:1]
    for c in L["clear"]:                                # scratch cells of the template
        ws[c].value = None

    # --- bill to (company + address from master)
    ws[L["bill_name"]] = head["company"]
    lines = wrap_address(head["loc"], C.BILL_TO_MAX_CHARS)
    cells = L["bill_addr"]
    if len(lines) > len(cells):                         # more lines than boxes -> join the rest
        lines = lines[:len(cells) - 1] + [" ".join(lines[len(cells) - 1:])]
    for cell, text in zip(cells, lines):
        ws[cell] = text

    # --- date, invoice no, PO
    ws[L["date"]] = dt.datetime(today.year, today.month, today.day)
    ws[L["date"]].number_format = "dd/mmm/yyyy"
    ws[L["inv"]] = inv_no

    def po_cell(label, cell, value, like_label, like_cell, text):
        for dst, src in ((label, like_label), (cell, like_cell)):
            if ws[dst].value is None and src is not None:
                ws[dst]._style = copy(ws[src]._style)
        if ws[label].value in (None, ""):
            ws[label] = text
        ws[cell] = value
        a = copy(ws[cell].alignment)
        a.horizontal = "center"
        ws[cell].alignment = a

    if head["po_no"]:
        po_cell(L["po_label"], L["po_no"], head["po_no"], None, None, "PO #")
    if head["po_date"] or head["po_date_raw"]:
        po_cell(L["po_date_label"], L["po_date"],
                dt.datetime.combine(head["po_date"], dt.time()) if head["po_date"] else head["po_date_raw"],
                L["po_label"], L["po_no"], "PO Date")
        if head["po_date"]:
            ws[L["po_date"]].number_format = "dd/mmm/yyyy"
        if not head["po_no"]:
            notes.append("PO date given without PO number")

    # --- lines: one block per person  [period / (type) / item / blank / leave or overtime]
    bcol, p0 = _ref(L["period"])
    it0 = _ref(L["item"])[1]
    t0 = _ref(L["type"])[1] if L["type"] else p0 + 1
    ex_text = L["leave_text"] or L["overtime_text"]
    ex_amt = L["leave_amt"] or L["overtime_amt"]
    ex0 = _ref(ex_text)[1]
    qcol, rcol, acol = _ref(L["qty"])[0], _ref(L["rate"])[0], _ref(L["amount"])[0]
    xcol = _ref(ex_amt)[0]
    m = dict(period=_snap(ws["%s%d" % (bcol, p0)]), type=_snap(ws["%s%d" % (bcol, t0)]),
             item=_snap(ws["%s%d" % (bcol, it0)]), qty=_snap(ws["%s%d" % (qcol, it0)]),
             rate=_snap(ws["%s%d" % (rcol, it0)]), amount=_snap(ws["%s%d" % (acol, it0)]),
             ex_text=_snap(ws["%s%d" % (bcol, ex0)]), ex_amt=_snap(ws["%s%d" % (xcol, ex0)]))
    for rng in list(ws.merged_cells.ranges):            # item / leave rows are merged B:F in the template
        if p0 <= rng.min_row <= L["desc_last"] and rng.min_col == 2 and rng.max_col == 6:
            ws.unmerge_cells(str(rng))
            c = ws["B%d" % rng.min_row]
            b = c.border
            c.border = Border(left=b.left, right=Side(), top=b.top, bottom=b.bottom)

    if len(recs) > 1:                                   # template underline in the Amount column would cut between people
        for row in range(p0, L["desc_last"] + 1):
            c = ws["%s%d" % (acol, row)]
            b = c.border
            if b.bottom is not None and b.bottom.style:
                c.border = Border(left=b.left, right=b.right, top=b.top, bottom=Side())

    r = p0
    amounts, leaves, overtimes, people = [], [], [], []
    for rec in recs:
        lv = leave_info(rec) if tcfg["leave"] == "line" else None
        ot = overtime_info(rec)
        if ot and not L["overtime_text"]:
            notes.append("%s: over time ignored - the %s template has no overtime line" % (rec["name"], client))
            ot = None
        extra = lv or ot
        p, t, it = r, r + 1, r + 2
        ex = r + 4 if extra else None
        end = ex or it
        if end > L["desc_last"]:
            fit = len(people)
            raise ValueError("too many people for one %s invoice: %d fit on the page, the group has %d. "
                             "Split the group (give some rows another Invoice Group number)"
                             % (client, fit, len(recs)))
        for row in range(p, end + 1):
            ws.row_dimensions[row].height = None
        # period / month line + (type)
        ws["%s%d" % (bcol, p)] = description_text(tcfg, rec)
        _apply(ws["%s%d" % (bcol, p)], m["period"])
        ws["%s%d" % (bcol, t)] = " (%s)" % rec["kind"] if (tcfg["show_type"] and rec["kind"]) else None
        _apply(ws["%s%d" % (bcol, t)], m["type"])
        # service line
        ws.merge_cells("B%d:F%d" % (it, it))
        item = ws["%s%d" % (bcol, it)]
        item.value = item_text(tcfg, rec)
        _apply(item, m["item"])
        if m["item"]["alignment"].wrap_text:            # wrapped cell: make the row tall enough
            ws.row_dimensions[it].height = 15 * max(1, math.ceil(len(item.value) / 85))
        else:                                           # otherwise shrink long text to fit the box
            al = copy(item.alignment)
            al.shrink_to_fit = True
            item.alignment = al
        q, rt, am = "%s%d" % (qcol, it), "%s%d" % (rcol, it), "%s%d" % (acol, it)
        ws[rt] = rec["rate"]
        if tcfg["leave"] == "qty":                      # Qty = days worked / Monthly Unit
            ws[q] = "=(%s-%s)/%s" % (fmt_num(rec["unit"]), fmt_num(rec["leave"]), fmt_num(rec["unit"])) \
                if rec["leave"] else 1
            ws[am] = "=ROUND(%s*%s,2)" % (q, rt)
            gross = round(rec["rate"] * (rec["unit"] - rec["leave"]) / rec["unit"] + 1e-9, 2)
        else:
            ws[q] = 1
            ws[am] = "=+%s" % rt
            gross = rec["rate"]
        _apply(ws[q], m["qty"])
        _apply(ws[rt], m["rate"])
        _apply(ws[am], m["amount"])
        amounts.append(am)
        # leave (HPH / AS Watson) or overtime (DFI) line
        leave_amt = ot_amt = 0
        if extra:
            ws.merge_cells("B%d:F%d" % (ex, ex))
            ws["%s%d" % (bcol, ex)] = lv[3] if lv else ot[2]
            _apply(ws["%s%d" % (bcol, ex)], m["ex_text"])
            xa = "%s%d" % (xcol, ex)
            if lv:
                ws[xa] = "=ROUND(%s*%s/%s,2)" % (rt, fmt_num(lv[0]), fmt_num(lv[1]))
                leaves.append(xa)
                leave_amt = lv[2]
            else:
                ws[xa] = "=ROUND(%s*%s/%s,2)" % (rt, fmt_num(ot[0]), C.OVERTIME_HOURS_PER_MONTH)
                overtimes.append(xa)
                ot_amt = ot[1]
            _apply(ws[xa], m["ex_amt"])
        people.append(dict(name=rec["name"], rate=rec["rate"], leave=leave_amt, overtime=ot_amt,
                           net=round(gross - leave_amt + ot_amt, 2)))
        r = end + 2                                     # one empty line between people

    parts = "+".join(amounts) + "".join("-" + x for x in leaves)
    if L["gst"]:
        ws[L["gst"]] = 0
        parts += "+" + L["gst"]
    parts += "".join("+" + x for x in overtimes)
    ws[L["total"]] = "=" + parts

    ws.print_area = L["print_area"]
    ws.page_setup.paperSize = 9
    ws.page_setup.orientation = "portrait"
    ws.page_setup.scale = None
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    wb.active = 0
    wb.calculation.fullCalcOnLoad = True
    wb.save(out_xlsx)
    return dict(people=people, total=round(sum(p["net"] for p in people), 2), notes=notes)


# --------------------------------------------------------------------------- pdf
class PdfMaker:
    """Excel (best quality, Windows) -> LibreOffice (fallback)."""

    def __init__(self):
        self.excel = None
        self.soffice = None
        if sys.platform.startswith("win"):
            try:
                import win32com.client                  # noqa
                self.excel = win32com.client.DispatchEx("Excel.Application")
                self.excel.Visible = False
                self.excel.DisplayAlerts = False
            except Exception as e:                      # noqa
                print("  (Microsoft Excel not available: %s)" % e)
                self.excel = None
        if self.excel is None:
            cands = [shutil.which("soffice"), shutil.which("libreoffice"),
                     r"C:\Program Files\LibreOffice\program\soffice.exe",
                     r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"]
            self.soffice = next((c for c in cands if c and os.path.exists(c)), None)
        self.engine = "Microsoft Excel" if self.excel else ("LibreOffice" if self.soffice else None)

    def convert(self, xlsx, pdf):
        xlsx, pdf = Path(xlsx).resolve(), Path(pdf).resolve()
        if pdf.exists():
            pdf.unlink()
        if self.excel is not None:
            wb = None
            try:
                wb = self.excel.Workbooks.Open(str(xlsx))
                wb.ExportAsFixedFormat(0, str(pdf))     # 0 = PDF
                try:
                    wb.Save()                           # stores calculated values in the .xlsx too
                except Exception:                       # noqa
                    pass
                return pdf.exists()
            except Exception as e:                      # noqa
                print("  Excel PDF export failed: %s" % e)
                return False
            finally:
                if wb is not None:
                    wb.Close(False)
        if self.soffice:
            subprocess.run([self.soffice, "--headless", "--convert-to", "pdf",
                            "--outdir", str(pdf.parent), str(xlsx)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
            return pdf.exists()
        return False

    def close(self):
        if self.excel is not None:
            try:
                self.excel.Quit()
            except Exception:                           # noqa
                pass


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="create the invoice again even if EMP ID + month + year is already in the register")
    ap.add_argument("--date", help="invoice date YYYY-MM-DD (default: today)")
    args = ap.parse_args()
    today = dt.datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else dt.date.today()

    need = [C.MASTER_FILE, C.INVOICE_LOG_FILE] + sorted({t["template_file"] for t in C.INVOICE_TYPES.values()})
    for f in need:
        if not Path(f).exists():
            sys.exit("ERROR: file not found: %s  (keep it next to this script)" % f)
    try:                                                # register must not be open in Excel
        open(C.INVOICE_LOG_FILE, "r+b").close()
    except PermissionError:
        sys.exit("ERROR: %s is open in Excel. Please close it and run again." % C.INVOICE_LOG_FILE)

    out = Path(C.OUTPUT_DIR)
    out.mkdir(exist_ok=True)
    Path(C.BACKUP_DIR).mkdir(exist_ok=True)
    shutil.copy2(C.INVOICE_LOG_FILE,
                 Path(C.BACKUP_DIR) / ("%s_%s%s" % (Path(C.INVOICE_LOG_FILE).stem,
                                                    dt.datetime.now().strftime("%Y%m%d_%H%M%S"),
                                                    Path(C.INVOICE_LOG_FILE).suffix)))

    rows, errors, bad_groups = read_master(C.MASTER_FILE)
    groups, gerrors = make_groups(rows, bad_groups)
    errors += gerrors
    log = InvoiceLog(C.INVOICE_LOG_FILE)
    pdfm = PdfMaker()
    print("Invoice date : %s" % today.strftime("%d-%b-%Y"))
    print("Master rows  : %d -> %d invoice(s)    PDF engine: %s" % (
        len(rows), len(groups), pdfm.engine or "NONE (only Excel files will be made)"))
    print("-" * 90)

    made, skipped = [], []
    try:
        for recs in groups:
            first = recs[0]
            who = ("%s (%s %02d/%d)" % (first["name"], first["itype"], first["month"], first["year"])
                   if len(recs) == 1 else
                   "%s group %s: %s" % (first["itype"], first["group"], ", ".join(r["name"] for r in recs)))
            try:
                client, tcfg = type_cfg(first["itype"])
                dups = [d for d in (log.already_invoiced(client, r) for r in recs) if d]
                if dups and not args.force:
                    skipped.append((who, "already invoiced as %s (use --force to repeat)" % dups[0]))
                    continue
                inv_no = log.next_number(client, today)
                label = first["name"] if len(recs) == 1 else "%d resources" % len(recs)
                base = safe_name("%s - %s" % (inv_no, label))
                folder = out / safe_name(client) if C.SEPARATE_FOLDER_PER_TYPE else out
                folder.mkdir(parents=True, exist_ok=True)
                xlsx, pdf = folder / (base + ".xlsx"), folder / (base + ".pdf")
                res = build_invoice(recs, client, tcfg, inv_no, today, xlsx)
                ok_pdf = pdfm.convert(xlsx, pdf) if pdfm.engine else False
                for r in recs:
                    log.append(client, r, inv_no, today)
                log.save()                              # saved after every invoice -> numbers never repeat
                made.append(inv_no)
                print("OK  %-18s %-28s total %12s  %s" % (
                    inv_no, label[:28], "{:,.2f}".format(res["total"]),
                    "xlsx+pdf" if ok_pdf else "xlsx only (PDF FAILED)"))
                if len(recs) > 1:
                    for p in res["people"]:
                        print("      %-28s rate %9s  leave %8s  OT %8s  = %10s" % (
                            p["name"][:28], "{:,.2f}".format(p["rate"]), "{:,.2f}".format(p["leave"]),
                            "{:,.2f}".format(p["overtime"]), "{:,.2f}".format(p["net"])))
                else:
                    p = res["people"][0]
                    print("      rate %s  leave %s  OT %s" % ("{:,.2f}".format(p["rate"]),
                          "{:,.2f}".format(p["leave"]), "{:,.2f}".format(p["overtime"])))
                for n in res["notes"]:
                    print("      note: %s" % n)
            except PermissionError as e:
                skipped.append((who, "file is open/locked: %s" % e.filename))
            except Exception as e:                      # noqa
                skipped.append((who, str(e).strip("'\"")))
    finally:
        pdfm.close()

    print("-" * 90)
    print("Created %d invoice(s) in '%s'%s" % (len(made), out, "  (one sub-folder per invoice type)" if C.SEPARATE_FOLDER_PER_TYPE else ""))
    for w, why in skipped:
        print("SKIPPED  %s -> %s" % (w, why))
    for e in errors:
        print("SKIPPED  %s" % e)
    if made and not pdfm.engine:
        print("NOTE: no Microsoft Excel / LibreOffice found, so no PDF was made.")
    return 0 if not (skipped or errors) else 2


if __name__ == "__main__":
    sys.exit(main())
