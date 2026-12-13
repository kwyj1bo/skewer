"use client";

import { useEffect, useRef, useState } from "react";
import AIConnection, { useAIConnection } from "./ai-connection";
import { postSSE } from "@/lib/sse";

type Msg = { fen?: string; role: "user" | "assistant"; text: string; steps?: string[]; verified?: boolean; error?: boolean };

type Props = {
  fen: string;
  previousFen?: string;
  lastMove?: string;
  scoutId?: string;
  opponent?: { playerId: number; username: string; timeClass?: string };
  rating?: number;
};

const TOOL_LABEL: Record<string, string> = {
  position_facts: "Reading the board",
  engine_eval: "Asking Stockfish",
  compare_last_move: "Comparing the move with Stockfish",
  human_eval: "Asking the human-move model",
  play_moves: "Checking the line",
  opponent_moves: "Looking up their games",
  scout_report: "Reading the report",
  similar_mistakes: "Finding similar mistakes",
  opening_knowledge: "Reading opening theory",
  query_games: "Querying their games",
  validator: "Re-checking moves",
};

const EXAMPLES = ["Why was the last move good or bad?", "What should I look for here?", "What does my opponent play here?"];

/**
 * Chat about the position on the board and the scouted opponent. The model
 * never calculates chess itself: every fact comes from a tool (python-chess,
 * Stockfish, the human-move network, the scout data), and named moves are
 * checked before the answer is shown.
 */
export default function AssistantPanel({ fen, previousFen, lastMove, scoutId, opponent, rating }: Props) {
  const { connection } = useAIConnection();
  const key = `skewer.assistant.${scoutId ?? "board"}`;
  const [thread, setThread] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [source, setSource] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(true);
  const end = useRef<HTMLDivElement>(null);
  const activeRequest = useRef<AbortController | null>(null);

  useEffect(() => () => activeRequest.current?.abort(), []);

  useEffect(() => {
    const ctl = new AbortController();
    fetch("/assistant/healthz", { signal: ctl.signal }).then((r) => r.ok ? r.json() : null)
      .then((r) => { if (r?.llm) setSource(r.llm); }).catch(() => {});
    return () => ctl.abort();
  }, []);

  useEffect(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(key) ?? "null");
      if (saved) { setThread(saved.thread); setMsgs(saved.msgs); setOpen(true); }
    } catch { /* ignore */ }
  }, [key]);
  useEffect(() => {
    if (thread) sessionStorage.setItem(key, JSON.stringify({ thread, msgs: msgs.slice(-30) }));
    end.current?.scrollIntoView({ block: "nearest" });
  }, [key, thread, msgs]);

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    const ctl = new AbortController();
    activeRequest.current = ctl;
    setBusy(true);
    setQ("");
    setMsgs((m) => [...m, { role: "user", text: question, fen }, { role: "assistant", text: "", steps: [], fen }]);
    const patch = (f: (m: Msg) => Msg) => setMsgs((all) => [...all.slice(0, -1), f(all[all.length - 1])]);
    try {
      let id = thread;
      if (!id) {
        const r = await fetch("/assistant/threads", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scoutId }), signal: ctl.signal });
        if (!r.ok) throw new Error("The assistant is not running.");
        id = (await r.json()).id as string;
        setThread(id);
      }
      await postSSE(`/assistant/threads/${id}/ask`, {
        question,
        context: { fen, previousFen, lastMove, scoutId, playerId: opponent?.playerId, username: opponent?.username, timeClass: opponent?.timeClass, rating },
      }, (e) => {
        const d = JSON.parse(e.data);
        if (e.event === "tool_call") patch((m) => ({ ...m, steps: [...(m.steps ?? []), TOOL_LABEL[d.name] ?? d.name] }));
        if (e.event === "tool_result" && d.name === "validator") patch((m) => ({ ...m, steps: [...(m.steps ?? []), TOOL_LABEL.validator] }));
        if (e.event === "answer") patch((m) => ({ ...m, text: d.text, verified: d.verified }));
        if (e.event === "error") patch((m) => ({ ...m, text: d.message, error: true }));
      }, ctl.signal, connection.apiKey ? {
        "x-assistant-api-key": connection.apiKey,
        ...(connection.model ? { "x-assistant-model": connection.model } : {}),
      } : undefined);
    } catch (err) {
      patch((m) => ({ ...m, text: err instanceof Error ? err.message : "Something went wrong.", error: true }));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button onClick={() => setOpen(true)} className="self-start rounded-md bg-panel px-3 py-2 text-left hover:bg-line">
        <span className="font-semibold text-mint">Ask about this position</span>
        <span className="block text-xs text-muted">Answers are built from Stockfish, the board and {opponent ? `${opponent.username}'s games` : "real games"}.</span>
      </button>
    );
  }

  return (
    <section className="flex flex-col gap-3 border-t border-line pt-4" aria-label="AI practice coach">
      <div className="flex items-center justify-between text-xs uppercase tracking-wider text-muted">
        <span>Practice coach</span>
        <button onClick={() => { setThread(null); setMsgs([]); sessionStorage.removeItem(key); }} className="normal-case hover:text-soft">New chat</button>
      </div>
      <AIConnection />
      {!connection.apiKey && source === "fake" && <p className="text-xs text-warn">Demo mode: deterministic tool results. Connect your key for AI explanations.</p>}
      <div className="flex max-h-[360px] flex-col gap-3 overflow-y-auto pr-1">
        {msgs.length === 0 && (
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLES.filter((e) => (opponent || !e.includes("opponent")) && (lastMove || !e.includes("last move"))).map((e) => (
              <button key={e} onClick={() => ask(e)} className="rounded-full bg-raised px-2.5 py-1 text-xs hover:bg-line">{e}</button>
            ))}
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <p key={i} className="self-end rounded-lg bg-line px-3 py-2">{m.text}</p>
        ) : (
          <div key={i} className="flex flex-col gap-1">
            {m.fen && m.fen !== fen && <p className="text-xs text-warn">This answer refers to an earlier board position.</p>}
            {m.steps && m.steps.length > 0 && <p className="text-xs text-faint">{m.steps.join(" · ")}</p>}
            {m.text
              ? <p className={`whitespace-pre-wrap leading-relaxed ${m.error ? "text-loss" : ""}`}>{m.text}</p>
              : <p className="text-faint">Thinking…</p>}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }} className="flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} maxLength={1000} aria-label="Ask the practice coach" placeholder="Ask about this position…"
          className="min-w-0 flex-1 rounded-md bg-ink px-3 py-2 outline-none ring-mint focus:ring-1" />
        <button disabled={busy || !q.trim()} className="rounded-md bg-mint px-3 py-2 font-semibold text-[#0b1415] disabled:opacity-40">Ask</button>
      </form>
    </section>
  );
}
