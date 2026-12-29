# -*- coding: utf-8 -*-
"""
Settings for step 2 (invoice generation).  Edit only this file if something changes.
Paths are relative to the folder where 2_generate_invoice.bat lives.

NOTHING about a client (company name, address, PO, service period, number format) is stored here -
all of it comes from master.xlsx and Invoice_number.xlsx.
"""

# ---------- files / folders ----------
MASTER_FILE      = "master.xlsx"           # master data
MASTER_SHEET     = None                    # None = first sheet
INVOICE_LOG_FILE = "Invoice_number.xlsx"   # invoice-number register: one sheet per Invoice Type
OUTPUT_DIR       = "Final Invoice"         # Excel + PDF are saved here
SEPARATE_FOLDER_PER_TYPE = True            # True -> sub-folders HPH, AS Watson, DFI inside the output folder
BACKUP_DIR       = "Backup"                # copy of Invoice_number.xlsx is kept here before each run

# ---------- calculation rules ----------
# Leave deduction = Rate x No. of Leave / divisor
#   "master" -> divisor = 'Monthly Unit' column of the master file;  or a fixed number such as 31
LEAVE_DIVISOR = "master"

# Overtime amount (DFI) = Rate x Hours / OVERTIME_HOURS_PER_MONTH   (22 days x 8 h = 176;
# this reproduces your sample: 2900 / 176 x 13.92 = 229.36)
OVERTIME_HOURS_PER_MONTH = 176

# Address lines under "Bill To": a line longer than this is split (after a comma if possible).
# You can also press Alt+Enter inside the Location cell of the master to choose the line breaks yourself.
BILL_TO_MAX_CHARS = 70

# ---------- invoice types ----------
# Key = value of 'Invoice Type' in master = name of the sheet in Invoice_number.xlsx (spaces / case ignored)
#   template_file / template_sheet : blank invoice to fill
#   month_text   : description when the Month column holds one month  (e.g. Nov  or  01/11/2026)
#   period_text  : description when the Month column holds a period    (e.g. "7 oct to 6 nov");
#                  None = use month_text with the month of the end date
#   item_text    : the service line  ({designation} {name} {from} {to})
#   show_type    : print " (Offshore)" from the 'Type' column
#   leave        : "line" = a "Less:- ... leave" line is deducted;  "qty" = Qty is reduced (days worked / Monthly Unit)
#   cells        : where each value goes in the template (desc_last = last row usable for lines)
INVOICE_TYPES = {
    "HPH": dict(
        template_file="template.xlsm", template_sheet="HPH",
        month_text="Service invoice for the month of {month}'{year}",
        period_text="Services from {start} through {end}",
        item_text="{designation} - {name}",
        show_type=True, leave="line",
        cells=dict(bill_name="B9", bill_addr=["B10", "B11", "B12"], date="H9", inv="I9",
                   po_label="H10", po_no="I10", po_date_label="H11", po_date="I11",
                   period="B18", type="B19", item="B20", qty="G20", rate="H20", amount="I20",
                   leave_text="B22", leave_amt="I22", overtime_text=None, overtime_amt=None,
                   gst=None, total="I36", print_area="B2:I48", clear=[],
                   desc_last=35),
    ),
    "AS Watson": dict(
        template_file="template.xlsm", template_sheet="AS Watson",
        month_text="Service invoice for the month of {month}'{year}",
        period_text="Services from {start} through {end}",
        item_text="{designation} - {name}",
        show_type=True, leave="line",
        cells=dict(bill_name="B10", bill_addr=["B11", "B12", "B13"], date="H10", inv="I10",
                   po_label="H11", po_no="I11", po_date_label="H12", po_date="I12",
                   period="B19", type="B20", item="B21", qty="G21", rate="H21", amount="I21",
                   leave_text="B23", leave_amt="I23", overtime_text=None, overtime_amt=None,
                   gst="I31", total="I42", print_area="B3:I54", clear=[],
                   desc_last=30),
    ),
    "DFI": dict(
        template_file="DFI.xlsm", template_sheet="DFI",
        month_text="Services for the month of {month}'{year}",
        period_text=None,
        item_text="{designation} - {name} - for the period {from} to {to}",
        show_type=False, leave="qty",
        cells=dict(bill_name="B10", bill_addr=["B11", "B12"], date="H10", inv="I10",
                   po_label="H11", po_no="I11", po_date_label="H12", po_date="I12",
                   period="B18", type=None, item="B20", qty="G20", rate="H20", amount="I20",
                   leave_text=None, leave_amt=None, overtime_text="B22", overtime_amt="I22",
                   gst=None, total="I37", print_area="B3:I49", clear=["K20", "K28"],
                   desc_last=35),
    ),
}
