export type NavTab =
  | "dashboard"
  | "generate"
  | "employees"
  | "documents"
  | "reconciliation"
  | "billing"
  | "exceptions"
  | "history"
  | "templates"
  | "settings";

export interface DocRecord {
  id: number;
  category: string;
  billing_period: string | null;
  filename: string;
  version: number;
  status: string;
  file_size: number | null;
  received_at: string | null;
  extraction_error: string | null;
}

export interface TemplateRecord {
  id: number;
  name: string;
  format: string;
  file_path: string;
  is_active: boolean;
  created_at: string;
}

export interface EligibleEmployee {
  emp_id: string | null;
  name: string;
  client: string;
}

export interface EmployeeDBRecord {
  id: number;
  employee_id: string | null;
  employee_name: string;
  client: string;
  location: string | null;
  billing_rate: string | null;
  currency: string;
  invoicing_reference: string | null;
  actual_invoicing: string | null;
  client_instructions: string | null;
  comments: string | null;
  source_filename: string;
  source_sheet: string;
  source_row: number;
  billing_period: string;
}

export interface ReconRecord {
  emp_id: string | null;
  name: string;
  client: string;
  status: string;
  bill_rate: string | null;
  currency: string;
  billing_type: string | null;
  timesheet_matched: boolean;
  po_matched: boolean;
  po_number: string | null;
  working_days: string | null;
  leave_days: string | null;
  errors: string[];
  warnings: string[];
}

export interface BillingCalcRecord {
  emp_id: string | null;
  name: string;
  client: string;
  po_number: string | null;
  billing_type: string | null;
  bill_rate: string | null;
  currency: string;
  monthly_divisor: string | null;
  working_days: string | null;
  working_hours: string | null;
  paid_leave_days: string;
  unpaid_leave_days: string;
  billable_units: string | null;
  gross_amount: string | null;
  leave_deduction: string;
  final_amount: string | null;
  validation_status: string;
  errors: string[];
  warnings: string[];
}

export interface ExceptionRecord {
  id: number;
  emp_id: string | null;
  employee_name: string | null;
  client: string | null;
  billing_period: string;
  exception_code: string;
  severity: string;
  message: string;
  source_filename: string | null;
  resolution_status: string;
  resolution_notes: string | null;
}

export interface InvoiceRecord {
  id: number;
  invoice_number: string;
  client: string;
  billing_period: string;
  status: string;
  currency: string;
  total_amount: string;
  pdf_path: string | null;
  approved_at: string | null;
}
