import React, { useState } from "react";
import {
  Bot,
  Calculator,
  FileText,
  FolderOpen,
  History,
  LayoutDashboard,
  MessageSquarePlus,
  Pencil,
  Receipt,
  Trash2,
  X,
} from "lucide-react";

export type NavTab =
  | "assistant"
  | "dashboard"
  | "generate"
  | "documents"
  | "billing"
  | "history"
  | "employees"
  | "reconciliation"
  | "exceptions"
  | "templates"
  | "settings";

export interface ChatSummary {
  id: string;
  title: string;
}

interface SidebarProps {
  active: NavTab;
  onSelect: (tab: NavTab) => void;
  open?: boolean;
  onClose?: () => void;
  chats?: ChatSummary[];
  activeChatId?: string;
  onSelectChat?: (id: string) => void;
  onNewChat?: () => void;
  onRenameChat?: (id: string, title: string) => void;
  onDeleteChat?: (id: string) => void;
}

const NAV_ITEMS: { id: NavTab; label: string; icon: React.ReactNode }[] = [
  { id: "assistant", label: "Assistant", icon: <Bot className="w-4 h-4" /> },
  { id: "dashboard", label: "Dashboard", icon: <LayoutDashboard className="w-4 h-4" /> },
  { id: "generate", label: "Generate Invoice", icon: <Receipt className="w-4 h-4" /> },
  { id: "documents", label: "Documents", icon: <FolderOpen className="w-4 h-4" /> },
  { id: "billing", label: "Review & Send", icon: <Calculator className="w-4 h-4" /> },
  { id: "history", label: "Invoice History", icon: <History className="w-4 h-4" /> },
];

export const Sidebar: React.FC<SidebarProps> = ({
  active,
  onSelect,
  open = false,
  onClose,
  chats = [],
  activeChatId,
  onSelectChat,
  onNewChat,
  onRenameChat,
  onDeleteChat,
}) => {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");

  const handleSelect = (id: NavTab) => {
    onSelect(id);
    onClose?.();
  };

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 bg-black/50 z-30 md:hidden"
          onClick={onClose}
        />
      )}
      <aside
        className={`fixed md:static inset-y-0 left-0 z-40 w-64 bg-slate-900 text-slate-100 border-r border-slate-800 flex flex-col shrink-0 h-full transform transition-transform duration-200 ${
          open ? "translate-x-0" : "-translate-x-full md:translate-x-0"
        }`}
      >
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-600 text-white flex items-center justify-center">
              <FileText className="w-4 h-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-white">Invoice_Final4</div>
              <div className="text-[11px] text-slate-400">Contractor Invoicing</div>
            </div>
          </div>
          {onClose && (
            <button onClick={onClose} className="md:hidden text-slate-400 hover:text-white">
              <X className="w-5 h-5" />
            </button>
          )}
        </div>

        <nav className="px-3 py-3 space-y-1 shrink-0">
          {NAV_ITEMS.map((item) => {
            const isActive = active === item.id;
            return (
              <button
                key={item.id}
                onClick={() => handleSelect(item.id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition-colors ${
                  isActive
                    ? "bg-blue-600 text-white font-medium"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="px-3 pt-2 pb-3 border-t border-slate-800 flex-1 flex flex-col min-h-0">
          {onNewChat && (
            <button
              onClick={() => {
                onNewChat();
                onSelect("assistant");
                onClose?.();
              }}
              className="w-full flex items-center justify-center gap-2 bg-slate-800 hover:bg-slate-700 text-white text-xs font-medium py-2 px-3 rounded-lg transition-colors shrink-0 mb-3"
            >
              <MessageSquarePlus className="w-3.5 h-3.5" />
              New Invoice Chat
            </button>
          )}
          <div className="text-[11px] font-semibold text-slate-500 uppercase px-2 mb-1.5 shrink-0">
            Recent Chats
          </div>
          <div className="flex-1 overflow-y-auto space-y-1 pr-1">
            {chats.map((c) => {
              const isCurrent = c.id === activeChatId && active === "assistant";
              return (
                <div
                  key={c.id}
                  className={`group flex items-center gap-1 px-2.5 py-1.5 rounded-md text-xs transition-colors ${
                    isCurrent
                      ? "bg-slate-800 text-white font-medium"
                      : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                  }`}
                >
                  {editingId === c.id ? (
                    <input
                      autoFocus
                      value={draftTitle}
                      onChange={(e) => setDraftTitle(e.target.value)}
                      onBlur={() => {
                        if (draftTitle.trim()) onRenameChat?.(c.id, draftTitle.trim());
                        setEditingId(null);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          if (draftTitle.trim()) onRenameChat?.(c.id, draftTitle.trim());
                          setEditingId(null);
                        }
                      }}
                      className="flex-1 bg-slate-950 text-white px-1.5 py-0.5 rounded text-xs outline-none"
                    />
                  ) : (
                    <>
                      <button
                        onClick={() => {
                          onSelectChat?.(c.id);
                          onSelect("assistant");
                          onClose?.();
                        }}
                        className="flex-1 text-left truncate"
                      >
                        {c.title}
                      </button>
                      <button
                        onClick={() => {
                          setEditingId(c.id);
                          setDraftTitle(c.title);
                        }}
                        className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-white p-0.5"
                        title="Rename"
                      >
                        <Pencil className="w-3 h-3" />
                      </button>
                      {chats.length > 1 && (
                        <button
                          onClick={() => onDeleteChat?.(c.id)}
                          className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-rose-400 p-0.5"
                          title="Delete"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      )}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        <div className="px-5 py-3 border-t border-slate-800 text-[11px] text-slate-400 shrink-0">
          Model: <span className="font-mono text-slate-200">openai/gpt-oss-120b</span>
        </div>
      </aside>
    </>
  );
};
