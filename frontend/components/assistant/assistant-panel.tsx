"use client";

import { useEffect, useRef, useState } from "react";
import { postSSE } from "@/lib/sse";

type Msg = { role: "user" | "assistant"; text: string; steps?: string[]; verified?: boolean; error?: boolean };

type Props = {
  fen: string;
  scoutId?: string;
  opponent?: { playerId: number; username: string; timeClass?: string };
  rating?: number;
};

const TOOL_LABEL: Record<string, string> = {
  position_facts: "Reading the board",
  engine_eval: "Asking Stockfish",
  human_eval: "Asking the human-move model",
  play_moves: "Checking the line",
  opponent_moves: "Looking up their games",
  scout_report: "Reading the report",
  similar_mistakes: "Finding similar mistakes",
  opening_knowledge: "Reading opening theory",
  query_games: "Querying their games",
  validator: "Re-checking moves",
};

const EXAMPLES = ["What's the best move here?", "What does my opponent play here?", "What tactics do they miss?"];

/**
 * Chat about the position on the board and the scouted opponent. The model
 * never calculates chess itself: every fact comes from a tool (python-chess,
 * Stockfish, the human-move network, the scout data), and named moves are
 * checked before the answer is shown.
 */
export default function AssistantPanel({ fen, scoutId, opponent, rating }: Props) {
  const key = `skewer.assistant.${scoutId ?? "board"}`;
  const [thread, setThread] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const end = useRef<HTMLDivElement>(null);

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
    setBusy(true);
    setQ("");
    setMsgs((m) => [...m, { role: "user", text: question }, { role: "assistant", text: "", steps: [] }]);
    const patch = (f: (m: Msg) => Msg) => setMsgs((all) => [...all.slice(0, -1), f(all[all.length - 1])]);
    try {
      let id = thread;
      if (!id) {
        const r = await fetch("/assistant/threads", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scoutId }) });
        if (!r.ok) throw new Error("The assistant is not running.");
        id = (await r.json()).id as string;
        setThread(id);
      }
      await postSSE(`/assistant/threads/${id}/ask`, {
        question,
        context: { fen, scoutId, playerId: opponent?.playerId, username: opponent?.username, timeClass: opponent?.timeClass, rating },
      }, (e) => {
        const d = JSON.parse(e.data);
        if (e.event === "tool_call") patch((m) => ({ ...m, steps: [...(m.steps ?? []), TOOL_LABEL[d.name] ?? d.name] }));
        if (e.event === "tool_result" && d.name === "validator") patch((m) => ({ ...m, steps: [...(m.steps ?? []), TOOL_LABEL.validator] }));
        if (e.event === "answer") patch((m) => ({ ...m, text: d.text, verified: d.verified }));
        if (e.event === "error") patch((m) => ({ ...m, text: d.message, error: true }));
      });
    } catch (err) {
      patch((m) => ({ ...m, text: err instanceof Error ? err.message : "Something went wrong.", error: true }));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button onClick={() => setOpen(true)} className="self-start rounded-md bg-[#1d2d2e] px-3 py-2 text-left hover:bg-[#2a3c3b]">
        <span className="font-semibold text-[#1dd5a0]">Ask about this position</span>
        <span className="block text-xs text-[#8fb3aa]">Answers are built from Stockfish, the board and {opponent ? `${opponent.username}'s games` : "real games"}.</span>
      </button>
    );
  }

  return (
    <section className="flex flex-col gap-2 rounded-lg border border-[#20302f] p-3">
      <div className="flex items-center justify-between text-xs uppercase tracking-wider text-[#8fb3aa]">
        <span>Assistant</span>
        <button onClick={() => { setThread(null); setMsgs([]); sessionStorage.removeItem(key); }} className="normal-case hover:text-[#cfe0dc]">New chat</button>
      </div>
      <div className="flex max-h-[360px] flex-col gap-3 overflow-y-auto pr-1">
        {msgs.length === 0 && (
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLES.filter((e) => opponent || !e.includes("opponent") && !e.includes("they")).map((e) => (
              <button key={e} onClick={() => ask(e)} className="rounded-full bg-[#20302f] px-2.5 py-1 text-xs hover:bg-[#2a3c3b]">{e}</button>
            ))}
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <p key={i} className="self-end rounded-lg bg-[#2a3c3b] px-3 py-2">{m.text}</p>
        ) : (
          <div key={i} className="flex flex-col gap-1">
            {m.steps && m.steps.length > 0 && <p className="text-xs text-[#6f918a]">{m.steps.join(" · ")}</p>}
            {m.text
              ? <p className={`whitespace-pre-wrap leading-relaxed ${m.error ? "text-[#ff8a7a]" : ""}`}>{m.text}</p>
              : <p className="text-[#6f918a]">Thinking…</p>}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }} className="flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} maxLength={1000} placeholder="Ask about the position or your opponent"
          className="min-w-0 flex-1 rounded-md bg-[#132021] px-3 py-2 outline-none ring-[#1dd5a0] focus:ring-1" />
        <button disabled={busy || !q.trim()} className="rounded-md bg-[#1dd5a0] px-3 py-2 font-semibold text-[#0b1415] disabled:opacity-40">Ask</button>
      </form>
    </section>
  );
}
