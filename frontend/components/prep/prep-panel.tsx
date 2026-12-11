"use client";

import { useState } from "react";
import { boldSpans, parseMarkdown } from "@/lib/markdown";

type Section = { key: string; title: string; goal: string; keep: boolean; text: string; verified: boolean | null; unverified: string[] };
type Prep = { id: string; status: string; sections: Section[]; document: string | null; error: string };

async function post<T>(url: string, body: unknown): Promise<T> {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "The assistant is not running.");
  return j as T;
}

/**
 * Match preparation: Skewer drafts a plan from the report, you choose the
 * sections, then each one is written from the report's own numbers (moves
 * are checked before you see them).
 */
export default function PrepPanel({ scoutId, opponent }: { scoutId: string; opponent: string }) {
  const [plan, setPlan] = useState<Prep | null>(null);
  const [keep, setKeep] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<"" | "plan" | "write">("");
  const [error, setError] = useState("");

  async function start(myColor: "white" | "black") {
    setBusy("plan"); setError("");
    try {
      const p = await post<Prep>("/assistant/prep", { scoutId, myColor, opponent });
      setPlan(p);
      setKeep(Object.fromEntries(p.sections.map((s) => [s.key, true])));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(""); }
  }

  async function write() {
    if (!plan) return;
    setBusy("write"); setError("");
    try {
      setPlan(await post<Prep>(`/assistant/prep/${plan.id}/approve`, { keep: plan.sections.filter((s) => keep[s.key]).map((s) => s.key) }));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(""); }
  }

  if (!plan) {
    return (
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-[#b9cfca]">You will play {opponent} with</span>
        {(["white", "black"] as const).map((c) => (
          <button key={c} disabled={!!busy} onClick={() => start(c)} className="rounded-md bg-[#1d2d2e] px-3 py-2 capitalize hover:bg-[#2a3c3b] disabled:opacity-50">{c}</button>
        ))}
        {busy && <span className="text-[#6f918a]">Drafting a plan…</span>}
        {error && <span className="text-[#ff8a7a]">{error}</span>}
      </div>
    );
  }

  if (plan.status === "done" && plan.document) {
    const unverified = plan.sections.flatMap((s) => s.unverified);
    return (
      <article className="flex flex-col gap-3 rounded-lg border border-[#20302f] p-5 text-sm leading-relaxed">
        {parseMarkdown(plan.document).map((b, i) => {
          const spans = (t: string) => boldSpans(t).map((s, j) => s.bold ? <strong key={j}>{s.text}</strong> : <span key={j}>{s.text}</span>);
          if (b.kind === "h1") return <h3 key={i} className="text-lg font-bold">{spans(b.text)}</h3>;
          if (b.kind === "h2") return <h4 key={i} className="mt-2 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">{spans(b.text)}</h4>;
          if (b.kind === "ul") return <ul key={i} className="list-disc pl-5">{b.items?.map((it, j) => <li key={j}>{spans(it)}</li>)}</ul>;
          return <p key={i}>{spans(b.text)}</p>;
        })}
        {unverified.length > 0 && <p className="text-xs text-[#ffd27a]">Check these moves on the board, they could not be verified: {unverified.join(", ")}</p>}
        <button onClick={() => setPlan(null)} className="self-start text-xs text-[#8fb3aa] hover:text-[#cfe0dc]">Start again</button>
      </article>
    );
  }

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="text-[#b9cfca]">The plan. Untick anything you don&apos;t need, then write it.</p>
      <ul className="flex flex-col gap-2">
        {plan.sections.map((s) => (
          <li key={s.key}>
            <label className="flex cursor-pointer gap-3 rounded-md bg-[#1d2d2e] px-3 py-2">
              <input type="checkbox" checked={!!keep[s.key]} onChange={(e) => setKeep((k) => ({ ...k, [s.key]: e.target.checked }))} className="mt-1 accent-[#1dd5a0]" />
              <span><span className="font-semibold">{s.title}</span><span className="block text-xs text-[#8fb3aa]">{s.goal}</span></span>
            </label>
          </li>
        ))}
      </ul>
      <div className="flex items-center gap-3">
        <button disabled={!!busy || !Object.values(keep).some(Boolean)} onClick={write}
          className="rounded-md bg-[#1dd5a0] px-4 py-2 font-semibold text-[#0b1415] disabled:opacity-40">Write the document</button>
        <button onClick={() => setPlan(null)} className="text-xs text-[#8fb3aa] hover:text-[#cfe0dc]">Cancel</button>
        {busy === "write" && <span className="text-[#6f918a]">Writing sections in parallel…</span>}
        {error && <span className="text-[#ff8a7a]">{error}</span>}
      </div>
    </div>
  );
}
