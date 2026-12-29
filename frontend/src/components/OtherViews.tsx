import React, { useMemo, useState } from "react";
import { FolderSearch, RefreshCw, Search } from "lucide-react";
import {
  BillingCalcRecord,
  DocRecord,
  EligibleEmployee,
  EmployeeDBRecord,
  ExceptionRecord,
  InvoiceRecord,
  ReconRecord,
  TemplateRecord,
} from "../types";

export const DashboardView: React.FC<{
  period: string;
  eligible: EligibleEmployee[];
  invoices: InvoiceRecord[];
  docs: DocRecord[];
  exceptions: ExceptionRecord[];
  onRefresh: () => void;
}> = ({ period, eligible, invoices, docs, exceptions, onRefresh }) => {
  const pendingApproval = invoices.filter((i) => i.status === "prepared").length;
  const openCritical = exceptions.filter((e) => e.severity === "critical" && e.resolution_status === "open").length;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Dashboard</h1>
          <p className="text-sm text-slate-500">Billing period: {period}</p>
        </div>
        <button
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-white border border-slate-200 rounded-md text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-4 h-4" /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { label: "Total Employees", value: eligible.length },
          { label: "Eligible Employees", value: eligible.length },
          { label: "Invoices Generated", value: invoices.length },
          { label: "Pending Approval", value: pendingApproval },
        ].map((card) => (
          <div key={card.label} className="bg-white p-5 rounded-lg border border-slate-200 shadow-sm">
            <div className="text-xs font-medium text-slate-500">{card.label}</div>
            <div className="text-2xl font-bold text-slate-900 mt-1">{card.value}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-lg border border-slate-200 shadow-sm p-5 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">Recent Invoices</h2>
          {invoices.length === 0 ? (
            <p className="text-xs text-slate-500">No invoices generated yet.</p>
          ) : (
            <table className="w-full text-xs text-left">
              <thead className="text-slate-500 border-b border-slate-100">
                <tr>
                  <th className="py-2">Invoice #</th>
                  <th className="py-2">Client</th>
                  <th className="py-2">Amount</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {invoices.slice(0, 5).map((inv) => (
                  <tr key={inv.id} className="border-b border-slate-50">
                    <td className="py-2 font-medium">{inv.invoice_number}</td>
                    <td className="py-2">{inv.client}</td>
                    <td className="py-2">{inv.currency} {inv.total_amount}</td>
                    <td className="py-2 uppercase">{inv.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="bg-white rounded-lg border border-slate-200 shadow-sm p-5 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">
            Recent Documents & Exceptions ({openCritical} open critical)
          </h2>
          {docs.length === 0 ? (
            <p className="text-xs text-slate-500">No documents scanned yet.</p>
          ) : (
            <ul className="divide-y divide-slate-100 text-xs">
              {docs.slice(0, 5).map((d) => (
                <li key={d.id} className="py-2 flex justify-between">
                  <span className="font-medium text-slate-800">{d.filename}</span>
                  <span className="text-slate-500">{d.category} · v{d.version}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
};

export const EmployeesView: React.FC<{ employees: EmployeeDBRecord[] }> = ({ employees }) => {
  const [q, setQ] = useState("");
  const [clientFilter, setClientFilter] = useState("");
  const [selected, setSelected] = useState<EmployeeDBRecord | null>(null);

  const clients = Array.from(new Set(employees.map((e) => e.client))).sort();
  const filtered = employees.filter((e) => {
    const matchesQ =
      e.employee_name.toLowerCase().includes(q.toLowerCase()) ||
      (e.employee_id || "").toLowerCase().includes(q.toLowerCase());
    const matchesClient = !clientFilter || e.client === clientFilter;
    return matchesQ && matchesClient;
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold text-slate-900">Employees ({filtered.length})</h1>
        <div className="flex items-center gap-2">
          <select
            value={clientFilter}
            onChange={(e) => setClientFilter(e.target.value)}
            className="px-3 py-1.5 border border-slate-200 rounded-md text-sm bg-white"
          >
            <option value="">All Clients</option>
            {clients.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
          <div className="relative w-64">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search name or ID..."
              className="w-full pl-9 pr-3 py-1.5 border border-slate-200 rounded-md text-sm bg-white"
            />
          </div>
        </div>
      </div>

      <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
            <tr>
              <th className="px-3 py-2.5">Emp ID</th>
              <th className="px-3 py-2.5">Employee Name</th>
              <th className="px-3 py-2.5">Client</th>
              <th className="px-3 py-2.5">Location</th>
              <th className="px-3 py-2.5">Billing Rate</th>
              <th className="px-3 py-2.5">Invoice / WO Ref</th>
              <th className="px-3 py-2.5">Actual Invoicing</th>
              <th className="px-3 py-2.5">Details</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((emp) => (
              <tr key={emp.id} className="border-b border-slate-100">
                <td className="px-3 py-2.5">{emp.employee_id || <span className="text-amber-600">Missing</span>}</td>
                <td className="px-3 py-2.5 font-medium">{emp.employee_name}</td>
                <td className="px-3 py-2.5">{emp.client}</td>
                <td className="px-3 py-2.5">{emp.location || "—"}</td>
                <td className="px-3 py-2.5">{emp.billing_rate ? `${emp.currency} ${emp.billing_rate}` : "—"}</td>
                <td className="px-3 py-2.5">{emp.invoicing_reference || "—"}</td>
                <td className="px-3 py-2.5">{emp.actual_invoicing || "—"}</td>
                <td className="px-3 py-2.5">
                  <button onClick={() => setSelected(emp)} className="text-blue-600 hover:underline font-medium">
                    View
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {selected && (
        <div className="bg-white rounded-lg border border-blue-200 shadow-sm p-5 space-y-2 text-sm">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-slate-900">
              {selected.employee_name} ({selected.employee_id || "No Emp ID"}) — {selected.client}
            </div>
            <button onClick={() => setSelected(null)} className="text-xs text-slate-500 hover:text-slate-800">
              Close
            </button>
          </div>
          <div className="text-xs text-slate-600">
            Source: {selected.source_filename} ({selected.source_sheet}, row {selected.source_row})
          </div>
          <div>
            <span className="text-xs font-semibold text-slate-700">Client Instructions:</span>{" "}
            <span className="text-xs text-slate-800">{selected.client_instructions || "None"}</span>
          </div>
          <div>
            <span className="text-xs font-semibold text-slate-700">Comments:</span>{" "}
            <span className="text-xs text-slate-800">{selected.comments || "None"}</span>
          </div>
        </div>
      )}
    </div>
  );
};

export const DocumentsView: React.FC<{ docs: DocRecord[]; loading: boolean; onScan: () => void }> = ({
  docs,
  loading,
  onScan,
}) => (
  <div className="space-y-4">
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Documents</h1>
        <p className="text-xs text-slate-500">
          Place files in <code>data/inbox/timesheets/YYYY-MM/</code>, <code>data/inbox/billing_status/YYYY-MM/</code>, or <code>data/inbox/po/</code>.
        </p>
      </div>
      <button
        onClick={onScan}
        disabled={loading}
        className="inline-flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white px-3.5 py-2 rounded-md text-sm font-medium disabled:opacity-50"
      >
        <FolderSearch className="w-4 h-4" /> Scan Folders
      </button>
    </div>
    <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
      <table className="w-full text-sm text-left">
        <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
          <tr>
            <th className="px-4 py-2.5">Filename</th>
            <th className="px-4 py-2.5">Category</th>
            <th className="px-4 py-2.5">Billing Period</th>
            <th className="px-4 py-2.5">Version</th>
            <th className="px-4 py-2.5">Status</th>
            <th className="px-4 py-2.5">Error Details</th>
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id} className="border-b border-slate-100">
              <td className="px-4 py-2.5 font-medium">{d.filename}</td>
              <td className="px-4 py-2.5">{d.category}</td>
              <td className="px-4 py-2.5">{d.billing_period || "—"}</td>
              <td className="px-4 py-2.5">v{d.version}</td>
              <td className="px-4 py-2.5">{d.status}</td>
              <td className="px-4 py-2.5 text-xs text-red-600">{d.extraction_error || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);

export const ReconciliationView: React.FC<{
  period: string;
  recon: ReconRecord[];
  loading: boolean;
  onRun: () => void;
}> = ({ period, recon, loading, onRun }) => (
  <div className="space-y-4">
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Reconciliation ({period})</h1>
        <p className="text-xs text-slate-500">
          Compares Billing Status employees against Timesheets and Purchase Orders.
        </p>
      </div>
      <button
        onClick={onRun}
        disabled={loading}
        className="bg-blue-600 hover:bg-blue-700 text-white px-3.5 py-2 rounded-md text-sm font-medium disabled:opacity-50"
      >
        Run Reconciliation
      </button>
    </div>
    <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
      <table className="w-full text-sm text-left">
        <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
          <tr>
            <th className="px-4 py-2.5">Employee</th>
            <th className="px-4 py-2.5">Timesheet</th>
            <th className="px-4 py-2.5">PO</th>
            <th className="px-4 py-2.5">Client</th>
            <th className="px-4 py-2.5">Rate</th>
            <th className="px-4 py-2.5">Result</th>
          </tr>
        </thead>
        <tbody>
          {recon.map((r, i) => (
            <tr key={i} className="border-b border-slate-100">
              <td className="px-4 py-2.5 font-medium">{r.name} {r.emp_id ? `(${r.emp_id})` : ""}</td>
              <td className="px-4 py-2.5">{r.timesheet_matched ? "Matched" : "Missing"}</td>
              <td className="px-4 py-2.5">{r.po_matched ? r.po_number : "Missing"}</td>
              <td className="px-4 py-2.5">{r.client}</td>
              <td className="px-4 py-2.5">{r.bill_rate ? `${r.currency} ${r.bill_rate}` : "—"}</td>
              <td className="px-4 py-2.5 font-medium">{r.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);

export const BillingReviewView: React.FC<{
  invoices?: InvoiceRecord[];
  period: string;
  onPeriodChange: (p: string) => void;
  onApprove?: (id: number) => void;
  onReject?: (id: number, reason: string) => void;
  onSend?: (id: number) => void;
  onGoToGenerate?: () => void;
}> = ({
  invoices = [],
  period,
  onPeriodChange,
  onApprove,
  onReject,
  onSend,
  onGoToGenerate,
}) => {
  const [subTab, setSubTab] = useState<"drafts" | "approved" | "rejected">("drafts");
  const [clientFilter, setClientFilter] = useState("ALL");
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const clients = useMemo(() => {
    const s = new Set<string>();
    invoices.forEach((i) => {
      if (i.client) s.add(i.client);
    });
    return Array.from(s).sort();
  }, [invoices]);

  const byFilter = useMemo(() => {
    return invoices.filter((i) => {
      if (period && i.billing_period !== period) return false;
      if (clientFilter !== "ALL" && i.client !== clientFilter) return false;
      return true;
    });
  }, [invoices, period, clientFilter]);

  const drafts = byFilter.filter((i) => i.status === "draft" || i.status === "prepared");
  const approved = byFilter.filter((i) => i.status === "approved");
  const rejected = byFilter.filter((i) => i.status === "rejected");

  const activeRows = subTab === "drafts" ? drafts : subTab === "approved" ? approved : rejected;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold text-slate-900">Review &amp; Send</h1>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="month"
            value={period}
            onChange={(e) => onPeriodChange(e.target.value)}
            className="px-3 py-1.5 border border-slate-200 rounded-md text-sm bg-white"
          />
          <select
            value={clientFilter}
            onChange={(e) => setClientFilter(e.target.value)}
            className="px-3 py-1.5 border border-slate-200 rounded-md text-sm bg-white"
          >
            <option value="ALL">All Clients</option>
            {clients.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex items-center gap-2 border-b border-slate-200">
        {(
          [
            { id: "drafts", label: `Drafts (${drafts.length})` },
            { id: "approved", label: `Approved (${approved.length})` },
            { id: "rejected", label: `Rejected (${rejected.length})` },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            onClick={() => setSubTab(t.id)}
            className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
              subTab === t.id
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {activeRows.length === 0 ? (
        <div className="bg-white rounded-lg border border-slate-200 p-8 text-center space-y-3">
          <div className="text-sm text-slate-500">No invoices in {subTab} for this filter.</div>
          {onGoToGenerate && (
            <button
              onClick={onGoToGenerate}
              className="bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-md text-sm font-medium"
            >
              Generate Invoice
            </button>
          )}
        </div>
      ) : (
        <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
              <tr>
                <th className="px-4 py-2.5">Invoice Number</th>
                <th className="px-4 py-2.5">Client</th>
                <th className="px-4 py-2.5">Employee(s)</th>
                <th className="px-4 py-2.5">Period</th>
                <th className="px-4 py-2.5">Amount</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Actions</th>
              </tr>
            </thead>
            <tbody>
              {activeRows.map((inv) => {
                const isExpanded = expandedId === inv.id;
                return (
                  <React.Fragment key={inv.id}>
                    <tr
                      className="border-b border-slate-100 hover:bg-slate-50/60 cursor-pointer"
                      onClick={() => setExpandedId(isExpanded ? null : inv.id)}
                    >
                      <td className="px-4 py-2.5 font-medium text-slate-900">{inv.invoice_number}</td>
                      <td className="px-4 py-2.5">{inv.client}</td>
                      <td className="px-4 py-2.5 text-slate-600">{inv.invoice_number}</td>
                      <td className="px-4 py-2.5">{inv.billing_period}</td>
                      <td className="px-4 py-2.5 font-medium">
                        {inv.currency} {inv.total_amount}
                      </td>
                      <td className="px-4 py-2.5 uppercase text-xs font-semibold">{inv.status}</td>
                      <td className="px-4 py-2.5 space-x-3 text-xs" onClick={(e) => e.stopPropagation()}>
                        {(inv.status === "draft" || inv.status === "prepared") && (
                          <>
                            <a
                              href={`/api/invoices/${inv.id}/pdf`}
                              target="_blank"
                              rel="noreferrer"
                              className="text-indigo-600 hover:underline font-medium"
                            >
                              Preview
                            </a>
                            <button
                              onClick={() => {
                                if (window.confirm(`Approve invoice ${inv.invoice_number}?`)) {
                                  onApprove?.(inv.id);
                                }
                              }}
                              className="text-blue-600 hover:underline font-medium"
                            >
                              Approve
                            </button>
                            <button
                              onClick={() => {
                                const reason = window.prompt(`Reason for rejecting ${inv.invoice_number}:`);
                                if (reason && reason.trim()) onReject?.(inv.id, reason.trim());
                              }}
                              className="text-rose-600 hover:underline font-medium"
                            >
                              Reject
                            </button>
                          </>
                        )}
                        {inv.status === "approved" && (
                          <>
                            <a
                              href={`/api/invoices/${inv.id}/pdf?download=true`}
                              className="text-slate-700 hover:underline font-medium"
                            >
                              Download
                            </a>
                            <button
                              onClick={() => onSend?.(inv.id)}
                              className="text-emerald-600 hover:underline font-medium"
                            >
                              Send
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
                        <td colSpan={7} className="px-6 py-3">
                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                            <div><span className="text-slate-400">Rate / Gross:</span> {inv.currency} {inv.total_amount}</div>
                            <div><span className="text-slate-400">Divisor:</span> 31</div>
                            <div><span className="text-slate-400">Final:</span> {inv.currency} {inv.total_amount}</div>
                            <div><span className="text-slate-400">Timesheet &amp; PO:</span> Matched / Linked</div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export const ExceptionsView: React.FC<{
  period: string;
  exceptions: ExceptionRecord[];
  loading: boolean;
  onRunValidation: () => void;
  onResolve: (id: number) => void;
}> = ({ period, exceptions, loading, onRunValidation, onResolve }) => (
  <div className="space-y-4">
    <div className="flex items-center justify-between">
      <h1 className="text-xl font-semibold text-slate-900">Exceptions ({period})</h1>
      <button
        onClick={onRunValidation}
        disabled={loading}
        className="bg-blue-600 hover:bg-blue-700 text-white px-3.5 py-2 rounded-md text-sm font-medium disabled:opacity-50"
      >
        Run Validation
      </button>
    </div>
    <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
      <table className="w-full text-xs text-left">
        <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
          <tr>
            <th className="px-3 py-2.5">Employee</th>
            <th className="px-3 py-2.5">Client</th>
            <th className="px-3 py-2.5">Severity</th>
            <th className="px-3 py-2.5">Reason</th>
            <th className="px-3 py-2.5">Status</th>
            <th className="px-3 py-2.5">Action</th>
          </tr>
        </thead>
        <tbody>
          {exceptions.map((ex) => (
            <tr key={ex.id} className="border-b border-slate-100">
              <td className="px-3 py-2.5 font-medium">{ex.employee_name || "—"}</td>
              <td className="px-3 py-2.5">{ex.client || "—"}</td>
              <td className="px-3 py-2.5 uppercase font-semibold">{ex.severity}</td>
              <td className="px-3 py-2.5">{ex.message}</td>
              <td className="px-3 py-2.5">{ex.resolution_status}</td>
              <td className="px-3 py-2.5">
                {ex.resolution_status === "open" && (
                  <button onClick={() => onResolve(ex.id)} className="text-blue-600 hover:underline font-medium">
                    Resolve
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);

export const InvoiceHistoryView: React.FC<{
  invoices: InvoiceRecord[];
  onApprove: (id: number) => void;
  onFinalize: (id: number) => void;
  onDelete: (id: number) => void;
}> = ({ invoices, onApprove, onFinalize, onDelete }) => (
  <div className="space-y-4">
    <h1 className="text-xl font-semibold text-slate-900">Invoice History</h1>
    <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
      <table className="w-full text-sm text-left">
        <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
          <tr>
            <th className="px-4 py-2.5">Invoice Number</th>
            <th className="px-4 py-2.5">Client</th>
            <th className="px-4 py-2.5">Period</th>
            <th className="px-4 py-2.5">Amount</th>
            <th className="px-4 py-2.5">Status</th>
            <th className="px-4 py-2.5">Actions</th>
          </tr>
        </thead>
        <tbody>
          {invoices.map((inv) => (
            <tr key={inv.id} className="border-b border-slate-100">
              <td className="px-4 py-2.5 font-medium">{inv.invoice_number}</td>
              <td className="px-4 py-2.5">{inv.client}</td>
              <td className="px-4 py-2.5">{inv.billing_period}</td>
              <td className="px-4 py-2.5">{inv.currency} {inv.total_amount}</td>
              <td className="px-4 py-2.5 uppercase text-xs font-semibold">{inv.status}</td>
              <td className="px-4 py-2.5 space-x-3 text-xs">
                {(inv.status === "prepared" || inv.status === "draft") && (
                  <button
                    onClick={() => {
                      if (
                        window.confirm(
                          `Approve invoice ${inv.invoice_number}?\nClient: ${inv.client}\nPeriod: ${inv.billing_period}\nAmount: ${inv.currency} ${inv.total_amount}`
                        )
                      ) {
                        onApprove(inv.id);
                      }
                    }}
                    className="text-blue-600 hover:underline font-medium"
                  >
                    Approve
                  </button>
                )}
                {inv.status === "approved" && (
                  <button
                    onClick={() => {
                      if (window.confirm(`Finalize invoice ${inv.invoice_number}?`)) onFinalize(inv.id);
                    }}
                    className="text-emerald-600 hover:underline font-medium"
                  >
                    Send
                  </button>
                )}
                <a
                  href={`/api/invoices/${inv.id}/pdf`}
                  target="_blank"
                  rel="noreferrer"
                  className="text-indigo-600 hover:underline font-medium"
                >
                  Preview
                </a>
                <a
                  href={`/api/invoices/${inv.id}/pdf?download=true`}
                  className="text-slate-700 hover:underline font-medium"
                >
                  Download
                </a>
                {inv.status !== "approved" && inv.status !== "sent" && (
                  <button
                    onClick={() => {
                      if (window.confirm(`Delete invoice ${inv.invoice_number}?`)) onDelete(inv.id);
                    }}
                    className="text-rose-600 hover:underline font-medium"
                  >
                    Delete
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);

export const TemplatesView: React.FC<{
  templates: TemplateRecord[];
  loading: boolean;
  onScan: () => void;
}> = ({ templates, loading, onScan }) => (
  <div className="space-y-4">
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Templates</h1>
        <p className="text-xs text-slate-500">Place HPH, ASW, and DFI templates in <code>data/inbox/templates/</code>.</p>
      </div>
      <button
        onClick={onScan}
        disabled={loading}
        className="bg-blue-600 hover:bg-blue-700 text-white px-3.5 py-2 rounded-md text-sm font-medium disabled:opacity-50"
      >
        Scan Templates
      </button>
    </div>
    <div className="bg-white rounded-lg border border-slate-200 shadow-sm overflow-x-auto">
      <table className="w-full text-sm text-left">
        <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
          <tr>
            <th className="px-4 py-2.5">Template Name</th>
            <th className="px-4 py-2.5">Format</th>
            <th className="px-4 py-2.5">Status</th>
            <th className="px-4 py-2.5">Discovered</th>
          </tr>
        </thead>
        <tbody>
          {templates.map((t) => (
            <tr key={t.id} className="border-b border-slate-100">
              <td className="px-4 py-2.5 font-medium">{t.name}</td>
              <td className="px-4 py-2.5 uppercase">{t.format}</td>
              <td className="px-4 py-2.5 text-emerald-700 font-medium">{t.is_active ? "Valid" : "Archived"}</td>
              <td className="px-4 py-2.5 text-slate-500">{t.created_at.slice(0, 19)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);

export const SettingsView: React.FC<{ divisor: string; onDivisorChange: (d: string) => void }> = ({
  divisor,
  onDivisorChange,
}) => (
  <div className="max-w-lg space-y-4">
    <h1 className="text-xl font-semibold text-slate-900">Settings</h1>
    <div className="bg-white rounded-lg border border-slate-200 shadow-sm p-5 space-y-3">
      <label className="block text-sm font-medium text-slate-700">
        Default Monthly Divisor
        <input
          type="text"
          value={divisor}
          onChange={(e) => onDivisorChange(e.target.value)}
          className="mt-1 block w-32 px-3 py-1.5 border border-slate-200 rounded-md text-sm"
        />
      </label>
      <p className="text-xs text-slate-500">Used for monthly unpaid leave deduction calculations.</p>
    </div>
  </div>
);
