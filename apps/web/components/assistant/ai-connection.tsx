"use client";

import { createContext, useContext, useState } from "react";
import { KeyRound, X } from "lucide-react";

type Connection = { apiKey: string; model: string };
const AIContext = createContext<{
  connection: Connection;
  connect: (next: Connection) => void;
}>({ connection: { apiKey: "", model: "" }, connect: () => {} });

/** Credentials live only in this tab's React memory, never browser storage. */
export function AIConnectionProvider({ children }: { children: React.ReactNode }) {
  const [connection, connect] = useState<Connection>({ apiKey: "", model: "" });
  return <AIContext.Provider value={{ connection, connect }}>{children}</AIContext.Provider>;
}

export const useAIConnection = () => useContext(AIContext);

export default function AIConnection() {
  const { connection, connect } = useAIConnection();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [model, setModel] = useState("");
  return (
    <div className="flex flex-col gap-3 border-b border-line pb-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-xs text-muted">
          <span className={`h-1.5 w-1.5 rounded-full ${connection.apiKey ? "bg-mint" : "bg-muted"}`} />
          {connection.apiKey ? "Your Anthropic key · this tab" : "Use your own AI key"}
        </span>
        <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1.5 text-xs font-medium text-mint">
          {open ? <X size={13} /> : <KeyRound size={13} />}{open ? "Close" : connection.apiKey ? "Manage" : "Connect AI"}
        </button>
      </div>
      {open && <form className="flex flex-col gap-3" onSubmit={(e) => {
        e.preventDefault();
        connect({ apiKey: draft.trim(), model: model.trim() });
        setDraft("");
        setOpen(false);
      }}>
        <label className="flex flex-col gap-1.5 text-xs text-soft">Anthropic API key
          <input type="password" autoComplete="off" spellCheck={false} required minLength={16} maxLength={256}
            value={draft} onChange={(e) => setDraft(e.target.value)} className="field text-sm" placeholder="Paste your API key" />
        </label>
        <label className="flex flex-col gap-1.5 text-xs text-soft">AI model
          <select value={model} onChange={(e) => setModel(e.target.value)} className="field text-sm">
            <option value="">Server default</option>
            <option value="claude-sonnet-4-6">Claude Sonnet 4.6</option>
            <option value="claude-opus-4-6">Claude Opus 4.6</option>
            <option value="claude-haiku-4-5">Claude Haiku 4.5</option>
          </select>
        </label>
        <p className="text-xs leading-relaxed text-muted">Kept in memory for this tab. Sent to the Skewer server to call Anthropic, never saved in your chat. Reload to clear it. Your provider may charge for requests.</p>
        <div className="flex items-center gap-3">
          <button className="primary-action text-xs">Connect key</button>
          {connection.apiKey && <button type="button" onClick={() => { connect({ apiKey: "", model: "" }); setOpen(false); }} className="text-xs text-muted">Disconnect</button>}
        </div>
      </form>}
    </div>
  );
}
