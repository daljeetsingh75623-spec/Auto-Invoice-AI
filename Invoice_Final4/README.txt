STEP 2 - CREATE INVOICES FROM MASTER DATA   (HPH, AS Watson, DFI)
==================================================================
Keep these in ONE folder:  master.xlsx, Invoice_number.xlsx, template.xlsm (HPH + AS Watson), DFI.xlsm
Close Invoice_number.xlsx, then double-click 2_generate_invoice.bat  ->  "Final Invoice" folder (Excel + PDF),
with a separate sub-folder per invoice type: Final Invoice\HPH, Final Invoice\AS Watson, Final Invoice\DFI.

All data comes from master.xlsx (nothing client-specific is stored in the code):
  company name -> Bill To line 1          Location -> Bill To address (long text is split after a comma;
                                          press Alt+Enter in the cell to choose the line breaks yourself)
  PO Number / PO date -> PO # / PO Date   Type -> (Offshore) line       Over time -> DFI overtime line
  Month column:
     a period   any of these is accepted (with or without year, "to" / "through" / "-"):
                  Nov 07,2026 to Dec 06, 2026  |  Nov 16 2026 through Dec 15 2026  |  7 oct to 6 nov
                -> "Services from November 7, 2026 through December 6, 2026"
                (without a year, the Year column = year of the END date, so "15 dec 14 jan" + 2027 works)
     one month  "nov" / "November" / 01-Nov-2026 -> "Service invoice for the month of November'2026"
                (DFI: "Services for the month of November'2026" + "for the period 01/November/2026 to 30/November/2026")

Invoice Group   (master column 'Invoice Group', optional)
                Rows of the same Invoice Type with the SAME group number go on ONE invoice (one invoice number,
                one date, one PO); each person gets his own lines (period, type, name, rate, leave / overtime),
                the total is the sum. Blank group = separate invoice per row (as before).
                Rules: the rows of a group must have the same company, PO number and PO date. Max people on one page:
                HPH 4, AS Watson 3 (2 if all have leave), DFI 3 - more gives a clear message, split the group.
                If one row of a group has an error, the whole group is skipped (nobody is left out silently).
                The register gets one row per person, all with the same invoice number.
Invoice number  = last number in that type's sheet of Invoice_number.xlsx + 1 (same format; new financial
                  year from April restarts at 1). Every invoice is added back to the register with today's date.
                  A new Invoice Type needs a sheet there with the last invoice number typed in.
Leave           HPH / AS Watson: "Less:- n Days leave(rate*n/Monthly Unit= amount)" is deducted.
                DFI: Qty = (Monthly Unit - leave) / Monthly Unit.
Overtime (DFI)  Rate x hours / 176 (set in config.py).  Master 'Over time' like 26_13.92 -> 13.92 hours.
Safety          Same EMP ID + month + year already in the register is skipped; use --force to repeat.
                Rows with missing data are skipped and listed at the end.
Settings (cell map, wording, leave divisor, new invoice types) are in config.py.
PDF needs Microsoft Excel (best) or LibreOffice.
