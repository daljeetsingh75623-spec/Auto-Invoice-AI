import React, { useMemo, useState } from "react";
import { Download, FileCheck2, Search } from "lucide-react";
import { EligibleEmployee } from "../types";

interface GenerateInvoiceViewProps {
  period: string;
  onPeriodChange: (p: string) => void;
  eligibleEmployees: EligibleEmployee[];
  loading: boolean;
  onGenerate: (empId: string | null, empName: string, billToAddress?: string) => Promise<any>;
}

export const GenerateInvoiceView: React.FC<GenerateInvoiceViewProps> = ({
  period,
  onPeriodChange,
  eligibleEmployees,
  loading,
  onGenerate,
}) => {
  const [search, setSearch] = useState("");
  const [selectedClient, setSelectedClient] = useState("ALL");
  const [selectedKey, setSelectedKey] = useState("");
  const [billToAddress, setBillToAddress] = useState("");
  const [result, setResult] = useState<any>(null);
  const [batchProgress, setBatchProgress] = useState<{ done: number; total: number } | null>(null);
  const [batchCreated, setBatchCreated] = useState<any[]>([]);
  const [batchFailed, setBatchFailed] = useState<{ name: string; reason: string }[]>([]);

  const normalizeClient = (client: string) => {
    const low = client.trim().toLowerCase();
    if (low.includes("hutchison") || low === "hph") return "Hutchison Ports";
    if (low.includes("watson") || low === "asw") return "A.S. WATSON";
    if (low.includes("dfi")) return "DFI Retail Group";
    if (low.includes("wipro")) return "WIPRO";
    return client.trim();
  };

  const clients = useMemo(() => {
    const set = new Set<string>();
    eligibleEmployees.forEach((e) => {
      if (e.client) set.add(normalizeClient(e.client));
    });
    return Array.from(set).sort();
  }, [eligibleEmployees]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return eligibleEmployees.filter((e) => {
      if (selectedClient !== "ALL" && normalizeClient(e.client) !== selectedClient) return false;
      if (!q) return true;
      return (
        e.name.toLowerCase().includes(q) ||
        (e.emp_id || "").toLowerCase().includes(q) ||
        e.client.toLowerCase().includes(q)
      );
    });
  }, [eligibleEmployees, search, selectedClient]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedKey) return;
    if (selectedKey === "__ALL__") {
      if (filtered.length === 0) return;
      setResult(null);
      setBatchCreated([]);
      setBatchFailed([]);
      setBatchProgress({ done: 0, total: filtered.length });
      const created: any[] = [];
      const failed: { name: string; reason: string }[] = [];
      for (let i = 0; i < filtered.length; i++) {
        const emp = filtered[i];
        try {
          const res = await onGenerate(emp.emp_id || null, emp.name, billToAddress);
          if (res) {
            created.push(res);
          } else {
            failed.push({ name: emp.name, reason: "Generation failed (missing data or server error)" });
          }
        } catch (err: any) {
          failed.push({ name: emp.name, reason: err?.message || "Unknown error" });
        }
        setBatchProgress({ done: i + 1, total: filtered.length });
      }
      setBatchCreated(created);
      setBatchFailed(failed);
      setBatchProgress(null);
      return;
    }
    const [empId, empName] = selectedKey.split("||");
    const res = await onGenerate(empId || null, empName, billToAddress);
    if (res) setResult(res);
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Generate Invoice</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Select an employee and billing month to generate an invoice.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="bg-white rounded-xl border border-slate-200 shadow-sm p-6 space-y-5">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="space-y-1.5">
            <label className="block text-sm font-medium text-slate-700">Client</label>
            <select
              value={selectedClient}
              onChange={(e) => {
                setSelectedClient(e.target.value);
                setSelectedKey("");
              }}
              className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="ALL">All Clients ({eligibleEmployees.length})</option>
              {clients.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label className="block text-sm font-medium text-slate-700">Billing Month</label>
            <input
              type="month"
              value={period}
              onChange={(e) => onPeriodChange(e.target.value)}
              className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label className="block text-sm font-medium text-slate-700">Employee</label>
            <span className="text-xs text-slate-500">{filtered.length} available</span>
          </div>
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              placeholder="Filter by Employee ID, name, or client..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <select
            value={selectedKey}
            onChange={(e) => setSelectedKey(e.target.value)}
            required
            className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">
              {filtered.length === 0 ? "No eligible employees for this period" : "Select Employee"}
            </option>
            {filtered.length > 0 && (
              <option value="__ALL__">
                All Employees ({filtered.length}) — Generate All
              </option>
            )}
            {filtered.map((emp, idx) => (
              <option key={idx} value={`${emp.emp_id || ""}||${emp.name}`}>
                {emp.emp_id ? `${emp.emp_id} — ` : ""}
                {emp.name} ({emp.client})
              </option>
            ))}
          </select>
        </div>

        <div className="pt-2">
          <button
            type="submit"
            disabled={loading || !!batchProgress || !selectedKey}
            className="bg-blue-600 hover:bg-blue-700 text-white px-5 py-2.5 rounded-lg text-sm font-medium shadow-sm disabled:opacity-50 transition-colors"
          >
            {batchProgress
              ? `Generating ${batchProgress.done} / ${batchProgress.total}...`
              : loading
              ? "Generating..."
              : "Generate Invoice"}
          </button>
        </div>
      </form>

      {(batchCreated.length > 0 || batchFailed.length > 0) && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
          <div className="flex flex-wrap items-center gap-3 text-sm font-semibold">
            <span className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700">
              Created: {batchCreated.length}
            </span>
            <span className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700">
              Failed / Skipped: {batchFailed.length}
            </span>
          </div>

          {batchCreated.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-slate-500 uppercase">Created Invoices</div>
              <div className="divide-y divide-slate-100 max-h-56 overflow-y-auto text-sm">
                {batchCreated.map((item, idx) => (
                  <div key={idx} className="py-2 flex items-center justify-between gap-4">
                    <div>
                      <span className="font-medium text-slate-900">{item.employee_name}</span>
                      <span className="text-slate-500 ml-2 text-xs">{item.invoice_number}</span>
                      {item.missing?.length > 0 && (
                        <div className="text-xs text-amber-600">
                          Missing: {item.missing.join("; ")}
                        </div>
                      )}
                    </div>
                    <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700">
                      {item.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {batchFailed.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-rose-600 uppercase">Could Not Create</div>
              <div className="divide-y divide-slate-100 max-h-56 overflow-y-auto text-sm">
                {batchFailed.map((item, idx) => (
                  <div key={idx} className="py-2 flex items-center justify-between gap-4">
                    <span className="font-medium text-slate-900">{item.name}</span>
                    <span className="text-xs text-rose-600">{item.reason}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {result && (
        <div className="bg-white rounded-lg border border-emerald-200 shadow-sm p-6 space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2 text-emerald-700 font-semibold">
              <FileCheck2 className="w-5 h-5" />
              <span>Invoice {result.invoice_number}</span>
            </div>
            <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700 uppercase">
              {result.status}
            </span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-sm">
            <div>
              <div className="text-xs text-slate-500">Employee</div>
              <div className="font-medium text-slate-900">
                {result.employee_name} {result.emp_id ? `(${result.emp_id})` : ""}
              </div>
            </div>
            <div>
              <div className="text-xs text-slate-500">Client</div>
              <div className="font-medium text-slate-900">{result.client}</div>
            </div>
            <div>
              <div className="text-xs text-slate-500">Billing Month</div>
              <div className="font-medium text-slate-900">{result.billing_period}</div>
            </div>
            <div>
              <div className="text-xs text-slate-500">PO Number</div>
              <div className="font-medium text-slate-900">{result.po_number || "—"}</div>
            </div>
            <div>
              <div className="text-xs text-slate-500">Gross Amount</div>
              <div className="font-medium text-slate-900">
                {result.currency} {result.gross_amount}
              </div>
            </div>
            <div>
              <div className="text-xs text-slate-500">Leave Deduction</div>
              <div className="font-medium text-red-600">
                -{result.currency} {result.leave_deduction}
              </div>
            </div>
            <div>
              <div className="text-xs text-slate-500">Final Amount</div>
              <div className="text-base font-bold text-slate-900">
                {result.currency} {result.final_amount}
              </div>
            </div>
          </div>
          <div className="pt-2">
            <a
              href={`/api/invoices/${result.id}/pdf`}
              className="inline-flex items-center gap-2 bg-slate-900 hover:bg-slate-800 text-white px-4 py-2 rounded-md text-sm font-medium"
            >
              <Download className="w-4 h-4" /> Download PDF
            </a>
          </div>
        </div>
      )}
    </div>
  );
};
