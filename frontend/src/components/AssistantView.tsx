import React, { useState } from "react";
import { CheckCircle2, Download, Eye, Send, Sparkles } from "lucide-react";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  preview?: {
    person: string;
    client: string;
    month: string;
    leave_days: string;
    amount: string;
    invoice_number: string;
    shared_with?: string[];
  };
  invoice?: {
    invoice_id: number;
    invoice_number: string;
    client: string;
    month: string;
    preview_url: string;
    download_url: string;
    shared_with?: string[];
  };
  missing?: string[];
  sourcePrompt?: string;
}

export interface AssistantChat {
  id: string;
  title: string;
  messages: ChatMessage[];
}

interface AssistantViewProps {
  chat: AssistantChat;
  onUpdateMessages: (chatId: string, updater: (prev: ChatMessage[]) => ChatMessage[]) => void;
  onAutoTitle: (chatId: string, title: string) => void;
}

const EXAMPLE_CARDS = [
  "Generate ASW all invoices for November 2026",
  "Generate Leung Nicola Manochai's invoice for November 2026",
  "Generate Praveen Kumar's invoice for November 2026",
  "Generate HPH all invoices for November 2026",
];

function formatMonthLabel(ym: string): string {
  const m = /^(\d{4})-(\d{2})$/.exec(ym.trim());
  if (!m) return ym;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, 1);
  return d.toLocaleDateString("en-US", { month: "long", year: "numeric" });
}

export const AssistantView: React.FC<AssistantViewProps> = ({
  chat,
  onUpdateMessages,
  onAutoTitle,
}) => {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  const sendPrompt = async (promptText: string, confirm = false) => {
    const text = promptText.trim();
    if (!text || loading) return;
    if (!confirm) {
      setInput("");
      if (chat.messages.length === 0) {
        onAutoTitle(chat.id, text.slice(0, 36));
      }
      onUpdateMessages(chat.id, (prev) => [
        ...prev,
        { id: `u-${Date.now()}`, role: "user", text },
      ]);
    }

    setLoading(true);
    try {
      const q = new URLSearchParams({ message: text, confirm: String(confirm) });
      const res = await fetch(`/api/assistant/chat?${q.toString()}`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Assistant request failed");

      onUpdateMessages(chat.id, (prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          text: data.message || "",
          preview: data.preview,
          invoice: data.invoice,
          missing: data.missing,
          sourcePrompt: text,
        },
      ]);
    } catch (err: any) {
      onUpdateMessages(chat.id, (prev) => [
        ...prev,
        { id: `e-${Date.now()}`, role: "assistant", text: err?.message || "Error contacting assistant" },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="flex-1 overflow-y-auto px-4 py-6">
        <div className="max-w-[800px] mx-auto w-full space-y-4">
          {chat.messages.length === 0 ? (
            <div className="py-12 space-y-6">
              <div className="text-center space-y-1.5">
                <Sparkles className="w-8 h-8 text-blue-600 mx-auto" />
                <h1 className="text-xl font-semibold text-slate-900">Invoice Assistant</h1>
                <p className="text-sm text-slate-500">
                  Preview details first, then confirm to build the combined PDF.
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {EXAMPLE_CARDS.map((ex, i) => (
                  <button
                    key={i}
                    onClick={() => sendPrompt(ex)}
                    className="text-left p-4 rounded-xl bg-white border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 text-sm text-slate-700 shadow-sm transition-colors"
                  >
                    {ex}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            chat.messages.map((m) => (
              <div
                key={m.id}
                className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
              >
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm space-y-3 ${
                    m.role === "user"
                      ? "bg-slate-900 text-white"
                      : "bg-white border border-slate-200 text-slate-800 shadow-sm"
                  }`}
                >
                  <div>{m.text}</div>

                  {m.missing && m.missing.length > 0 && (
                    <ul className="list-disc pl-5 text-xs text-rose-600 space-y-0.5">
                      {m.missing.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  )}

                  {m.preview && (
                    <div className="bg-slate-50 rounded-lg border border-slate-200 p-3.5 space-y-2.5 text-xs">
                      <div className="font-semibold text-slate-900">Invoice Preview</div>
                      <div className="grid grid-cols-2 gap-2">
                        <div><span className="text-slate-500">Person:</span> {m.preview.person}</div>
                        <div><span className="text-slate-500">Client:</span> {m.preview.client}</div>
                        <div><span className="text-slate-500">Month:</span> {formatMonthLabel(m.preview.month)}</div>
                        <div><span className="text-slate-500">Leave:</span> {m.preview.leave_days} day(s)</div>
                        <div><span className="text-slate-500">Amount:</span> {m.preview.amount}</div>
                        <div><span className="text-slate-500">Invoice #:</span> {m.preview.invoice_number}</div>
                      </div>
                      {m.sourcePrompt && (
                        <div className="flex items-center gap-2 pt-1">
                          <button
                            onClick={() => sendPrompt(m.sourcePrompt!, true)}
                            disabled={loading}
                            className="bg-blue-600 hover:bg-blue-700 text-white px-4 py-1.5 rounded-md font-medium disabled:opacity-50"
                          >
                            Confirm
                          </button>
                          <button
                            onClick={() =>
                              onUpdateMessages(chat.id, (prev) => [
                                ...prev,
                                { id: `c-${Date.now()}`, role: "assistant", text: "Cancelled." },
                              ])
                            }
                            disabled={loading}
                            className="bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 px-4 py-1.5 rounded-md font-medium"
                          >
                            Cancel
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {m.invoice && (
                    <div className="bg-emerald-50/50 rounded-lg border border-emerald-200 p-3.5 space-y-2 text-xs">
                      <div className="flex items-center gap-1.5 text-emerald-700 font-semibold">
                        <CheckCircle2 className="w-4 h-4" />
                        <span>{m.invoice.invoice_number}</span>
                      </div>
                      <div className="flex items-center gap-3 pt-1">
                        <a
                          href={m.invoice.preview_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white px-3 py-1.5 rounded-md font-medium"
                        >
                          <Eye className="w-3.5 h-3.5" /> Preview
                        </a>
                        <a
                          href={m.invoice.download_url}
                          className="inline-flex items-center gap-1.5 bg-slate-800 hover:bg-slate-900 text-white px-3 py-1.5 rounded-md font-medium"
                        >
                          <Download className="w-3.5 h-3.5" /> Download
                        </a>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      <div className="px-4 py-3 border-t border-slate-200 bg-slate-50 shrink-0">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendPrompt(input);
          }}
          className="max-w-[800px] mx-auto w-full flex items-center gap-2"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="e.g. Generate Mohit Gupta's invoice for November 2026"
            className="flex-1 px-4 py-2.5 bg-white border border-slate-200 rounded-xl text-sm shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="bg-blue-600 hover:bg-blue-700 text-white px-4 py-2.5 rounded-xl text-sm font-medium disabled:opacity-50 inline-flex items-center gap-1.5 shadow-sm"
          >
            <Send className="w-4 h-4" />
            Send
          </button>
        </form>
      </div>
    </div>
  );
};
