import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Menu } from "lucide-react";
import { AssistantChat, AssistantView, ChatMessage } from "./components/AssistantView";
import { Sidebar, NavTab } from "./components/Sidebar";
import { GenerateInvoiceView } from "./components/GenerateInvoiceView";
import {
  BillingReviewView,
  DashboardView,
  DocumentsView,
  EmployeesView,
  ExceptionsView,
  InvoiceHistoryView,
  ReconciliationView,
  SettingsView,
  TemplatesView,
} from "./components/OtherViews";
import {
  BillingCalcRecord,
  DocRecord,
  EligibleEmployee,
  EmployeeDBRecord,
  ExceptionRecord,
  InvoiceRecord,
  NavTab as _UnusedNavTab,
  ReconRecord,
  TemplateRecord,
} from "./types";

export default function App() {
  const [tab, setTab] = useState<NavTab>(() => {
    if (window.location.pathname === "/assistant") return "assistant";
    if (window.location.pathname === "/review-and-send") return "billing";
    return "generate";
  });
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [chats, setChats] = useState<AssistantChat[]>([
    { id: "chat-1", title: "New Invoice Chat", messages: [] },
  ]);
  const [activeChatId, setActiveChatId] = useState("chat-1");

  const activeChat = chats.find((c) => c.id === activeChatId) || chats[0];

  const handleNewChat = () => {
    const id = `chat-${Date.now()}`;
    setChats((prev) => [{ id, title: "New Invoice Chat", messages: [] }, ...prev]);
    setActiveChatId(id);
  };

  const handleRenameChat = (id: string, title: string) => {
    setChats((prev) => prev.map((c) => (c.id === id ? { ...c, title } : c)));
  };

  const handleDeleteChat = (id: string) => {
    setChats((prev) => {
      const next = prev.filter((c) => c.id !== id);
      if (id === activeChatId && next.length > 0) setActiveChatId(next[0].id);
      return next;
    });
  };

  const handleUpdateMessages = (chatId: string, updater: (prev: ChatMessage[]) => ChatMessage[]) => {
    setChats((prev) => prev.map((c) => (c.id === chatId ? { ...c, messages: updater(c.messages) } : c)));
  };

  const handleAutoTitle = (chatId: string, title: string) => {
    setChats((prev) => prev.map((c) => (c.id === chatId ? { ...c, title } : c)));
  };

  const handleSelectTab = (next: NavTab) => {
    setTab(next);
    const targetPath = next === "assistant" ? "/assistant" : "/";
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, "", targetPath);
    }
  };
  const [period, setPeriod] = useState("2026-11");
  const [divisor, setDivisor] = useState("31");
  const [docs, setDocs] = useState<DocRecord[]>([]);
  const [templates, setTemplates] = useState<TemplateRecord[]>([]);
  const [eligible, setEligible] = useState<EligibleEmployee[]>([]);
  const [employees, setEmployees] = useState<EmployeeDBRecord[]>([]);
  const [recon, setRecon] = useState<ReconRecord[]>([]);
  const [calcs, setCalcs] = useState<BillingCalcRecord[]>([]);
  const [exceptions, setExceptions] = useState<ExceptionRecord[]>([]);
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAll = async (targetPeriod = period) => {
    try {
      const [dRes, tRes, iRes, eRes, exRes, empRes] = await Promise.all([
        fetch("/api/documents"),
        fetch("/api/templates"),
        fetch("/api/invoices"),
        fetch(`/api/invoices/eligible-employees?billing_period=${targetPeriod}`),
        fetch(`/api/validation/exceptions?billing_period=${targetPeriod}`),
        fetch(`/api/employees?billing_period=${targetPeriod}`),
      ]);
      if (dRes.ok) setDocs(await dRes.json());
      if (tRes.ok) setTemplates(await tRes.json());
      if (iRes.ok) setInvoices(await iRes.json());
      if (eRes.ok) setEligible(await eRes.json());
      if (exRes.ok) setExceptions(await exRes.json());
      if (empRes.ok) setEmployees(await empRes.json());
    } catch {
      setError("Failed to connect to backend API.");
    }
  };

  useEffect(() => {
    loadAll(period);
  }, [period]);

  const handleScanFolders = async () => {
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const res = await fetch("/api/ingestion/scan", { method: "POST" });
      const data = await res.json();
      setMessage(`Scanned ${data.scanned_files} file(s), imported ${data.imported.length}, skipped ${data.skipped_duplicates} duplicate(s).`);
      await loadAll();
    } catch {
      setError("Folder scan failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleScanTemplates = async () => {
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const res = await fetch("/api/templates/scan", { method: "POST" });
      const data = await res.json();
      setMessage(`Scanned templates: ${data.templates.length} valid, ${data.missing_types.length} missing.`);
      await loadAll();
    } catch {
      setError("Template scan failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleRunRecon = async () => {
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const res = await fetch(`/api/reconciliation/run?billing_period=${period}`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Reconciliation failed");
      setRecon(data.results || []);
      setMessage(`Reconciled ${data.count} employee(s) for ${period}.`);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleCalculateBilling = async () => {
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const res = await fetch(
        `/api/billing/calculate?billing_period=${period}&monthly_divisor=${encodeURIComponent(divisor)}`,
        { method: "POST" }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Billing calculation failed");
      setCalcs(data.calculations || []);
      setMessage(`Calculated billing for ${data.count} employee(s).`);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleRunValidation = async () => {
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const res = await fetch(
        `/api/validation/run?billing_period=${period}&monthly_divisor=${encodeURIComponent(divisor)}`,
        { method: "POST" }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Validation failed");
      setMessage(`Validated ${data.summary.total_checked} employee(s).`);
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleResolveException = async (id: number) => {
    const notes = window.prompt("Enter resolution notes:");
    if (!notes || !notes.trim()) return;
    try {
      const res = await fetch(
        `/api/validation/exceptions/${id}/resolve?resolution_notes=${encodeURIComponent(notes)}`,
        { method: "POST" }
      );
      if (!res.ok) throw new Error("Failed to resolve exception");
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const handleGenerateInvoice = async (empId: string | null, empName: string) => {
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const q = new URLSearchParams({ billing_period: period, monthly_divisor: divisor });
      if (empId) q.set("emp_id", empId);
      else q.set("employee_name", empName);
      const res = await fetch(`/api/invoices/generate?${q.toString()}`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Invoice generation failed");
      const missingNote = data.missing?.length ? ` (Missing: ${data.missing.join("; ")})` : "";
      setMessage(`Generated invoice ${data.invoice_number}.${missingNote}`);
      await loadAll();
      return data;
    } catch (e: any) {
      setError(e.message);
      return null;
    } finally {
      setLoading(false);
    }
  };

  const handleInvoiceAction = async (id: number, action: "approve" | "finalize") => {
    setError(null);
    try {
      const res = await fetch(`/api/invoices/${id}/${action}`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `${action} failed`);
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const handleDeleteInvoice = async (id: number) => {
    setError(null);
    try {
      const res = await fetch(`/api/invoices/${id}`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Delete failed");
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <div className="h-[100dvh] overflow-hidden flex bg-slate-50 text-slate-900">
      <Sidebar
        active={tab}
        onSelect={handleSelectTab}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        chats={chats}
        activeChatId={activeChat.id}
        onSelectChat={setActiveChatId}
        onNewChat={handleNewChat}
        onRenameChat={handleRenameChat}
        onDeleteChat={handleDeleteChat}
      />
      <main className={`flex-1 flex flex-col min-h-0 ${tab === "assistant" ? "overflow-hidden" : "p-4 sm:p-6 lg:p-8 overflow-y-auto space-y-5"}`}>
        <div className={`md:hidden flex items-center gap-3 pb-2 border-b border-slate-200 ${tab === "assistant" ? "px-4 pt-3" : ""}`}>
          <button
            onClick={() => setSidebarOpen(true)}
            className="p-2 rounded-lg bg-slate-900 text-white"
            aria-label="Open menu"
          >
            <Menu className="w-5 h-5" />
          </button>
          <span className="font-semibold text-sm text-slate-900">Invoice_Final4</span>
        </div>
        {message && (
          <div className="flex items-center gap-2 bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-md text-sm">
            <CheckCircle2 className="w-4 h-4 shrink-0" /> {message}
          </div>
        )}
        {error && (
          <div className="flex items-center gap-2 bg-red-50 border border-red-200 text-red-800 px-4 py-2.5 rounded-md text-sm">
            <AlertCircle className="w-4 h-4 shrink-0" /> {error}
          </div>
        )}

        {tab === "assistant" && (
          <AssistantView
            chat={activeChat}
            onUpdateMessages={handleUpdateMessages}
            onAutoTitle={handleAutoTitle}
          />
        )}

        {tab === "dashboard" && (
          <DashboardView
            period={period}
            eligible={eligible}
            invoices={invoices}
            docs={docs}
            exceptions={exceptions}
            onRefresh={() => loadAll()}
          />
        )}
        {tab === "generate" && (
          <GenerateInvoiceView
            period={period}
            onPeriodChange={setPeriod}
            eligibleEmployees={eligible}
            loading={loading}
            onGenerate={handleGenerateInvoice}
          />
        )}
        {tab === "employees" && <EmployeesView employees={employees} />}
        {tab === "documents" && <DocumentsView docs={docs} loading={loading} onScan={handleScanFolders} />}
        {tab === "reconciliation" && (
          <ReconciliationView period={period} recon={recon} loading={loading} onRun={handleRunRecon} />
        )}
        {tab === "billing" && (
          <BillingReviewView
            invoices={invoices}
            period={period}
            onPeriodChange={setPeriod}
            onApprove={(id) => handleInvoiceAction(id, "approve")}
            onReject={async (id, reason) => {
              const res = await fetch(`/api/invoices/${id}/reject?reason=${encodeURIComponent(reason)}`, { method: "POST" });
              if (res.ok) await loadAll();
            }}
            onSend={async (id) => {
              const res = await fetch(`/api/invoices/${id}/send`, { method: "POST" });
              const data = await res.json();
              if (!res.ok) setError(data.detail || "Send failed");
              else {
                setMessage(data.sent ? "Invoice sent." : "Email disabled (EMAIL_ENABLED=false); preview ready.");
                await loadAll();
              }
            }}
            onGoToGenerate={() => handleSelectTab("generate")}
          />
        )}
        {tab === "exceptions" && (
          <ExceptionsView
            period={period}
            exceptions={exceptions}
            loading={loading}
            onRunValidation={handleRunValidation}
            onResolve={handleResolveException}
          />
        )}
        {tab === "history" && (
          <InvoiceHistoryView
            invoices={invoices}
            onApprove={(id) => handleInvoiceAction(id, "approve")}
            onFinalize={(id) => handleInvoiceAction(id, "finalize")}
            onDelete={handleDeleteInvoice}
          />
        )}
        {tab === "templates" && (
          <TemplatesView templates={templates} loading={loading} onScan={handleScanTemplates} />
        )}
        {tab === "settings" && <SettingsView divisor={divisor} onDivisorChange={setDivisor} />}
      </main>
    </div>
  );
}
