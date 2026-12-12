"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import PlayBoard from "@/components/board/play-board";
import type { Mistake, OpeningLine, Patterns, Priority, Report, SimilarMistake, WDL } from "@/lib/types";
import { cn } from "@/lib/utils";

export const RED = "rgba(235, 97, 80, 0.85)";
export const GREEN = "rgba(29, 213, 160, 0.85)";

export const pct = (x: number) => `${Math.round(x * 100)}%`;

export const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
export const total = (ms: { games: number }[]) => ms.reduce((s, m) => s + m.games, 0);

export function fmtClock(s: number) {
  return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s}s`;
}

export function Section({ id, title, hint, children }: { id?: string; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-6">
      <h2 className="font-[family-name:var(--font-display)] text-2xl font-extrabold tracking-tight">{title}</h2>
      {hint && <p className="mb-3 mt-1 text-xs text-[#6f918a]">{hint}</p>}
      <div className={hint ? "" : "mt-3"}>{children}</div>
    </section>
  );
}

export function OldStat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="rounded-lg bg-[#1d2d2e] p-4">
      <p className="text-xs uppercase tracking-widest text-[#8fb3aa]">{label}</p>
      <p className="mt-1 text-3xl font-bold">{value}</p>
      <p className="text-xs text-[#8fb3aa]">{sub}</p>
    </div>
  );
}

export function Fact({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-lg bg-[#1d2d2e] px-3 py-2">
      <dt className="text-xs text-[#8fb3aa]">{k}</dt>
      <dd className="text-lg font-semibold">{v}</dd>
    </div>
  );
}

export function PriorityList({ items, empty }: { items: Priority[]; empty: string }) {
  if (items.length === 0) return <p className="text-sm text-[#8fb3aa]">{empty}</p>;
  const badge = { high: "bg-[#1dd5a0] text-[#07272e]", medium: "bg-[#ffd27a] text-[#3a2a00]", low: "bg-[#2a3c3b] text-[#b9cfca]" };
  return (
    <ul className="flex flex-col gap-2">
      {items.map((p) => (
        <li key={p.youPlay + p.line} className="rounded-lg bg-[#1d2d2e] px-4 py-3 text-sm">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold">{p.line}</span>
            <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${badge[p.confidence]}`}>{p.confidence}</span>
          </div>
          <p className="text-[#b9cfca]">
            You have {p.youPlay}. They score {pct(p.oppScore)} over {p.games} games (likely {pct(p.oppScoreLow)}–{pct(p.oppScoreHigh)}); {pct(p.share)} of their games with that colour.
          </p>
        </li>
      ))}
    </ul>
  );
}

export function OpeningTable({ rows }: { rows: OpeningLine[] }) {
  if (rows.length === 0) return <p className="text-sm text-[#8fb3aa]">No games.</p>;
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs uppercase tracking-wider text-[#8fb3aa]">
        <tr><th className="py-1 font-normal">Opening</th><th className="font-normal text-right">Games</th><th className="font-normal text-right">Score</th><th className="font-normal text-right">Acc.</th></tr>
      </thead>
      <tbody>
        {rows.slice(0, 10).map((o) => (
          <tr key={o.family} className="border-t border-[#2a3c3b]" title={o.name}>
            <td className="py-1.5 pr-2">{o.family}<span className="ml-2 text-xs text-[#6f918a]">{o.eco}</span></td>
            <td className="text-right">{o.record.games}</td>
            <td className="text-right"><ScoreCell r={o.record} /></td>
            <td className="text-right text-[#b9cfca]">{o.accuracy ?? "–"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ScoreCell({ r }: { r: WDL }) {
  const color = r.score >= 0.6 ? "text-[#1dd5a0]" : r.score < 0.4 ? "text-[#ff8a7a]" : "";
  return <span className={color} title={`+${r.wins} =${r.draws} −${r.losses}, likely ${pct(r.scoreLow)}–${pct(r.scoreHigh)}`}>{pct(r.score)}</span>;
}

export function ShareBars({ items }: { items: { label: string; share: number; note: string }[] }) {
  if (items.length === 0) return <p className="text-sm text-[#8fb3aa]">No games.</p>;
  return (
    <ul className="flex flex-col gap-1.5 text-sm">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-3">
          <span className="w-16 shrink-0 font-semibold">{i.label}</span>
          <span className="h-2 flex-1 overflow-hidden rounded-full bg-[#20302f]">
            <span className="block h-full bg-[#1dd5a0]" style={{ width: `${i.share * 100}%` }} />
          </span>
          <span className="w-44 shrink-0 text-right text-xs text-[#8fb3aa]">{pct(i.share)} · {i.note}</span>
        </li>
      ))}
    </ul>
  );
}

// The human-move networks are trained on Lichess ratings; Chess.com ratings run about 300 points lower.
export function lichessRating(r: Report): number | undefined {
  const v = r.player.ratings?.[r.timeClass];
  if (!v) return undefined;
  return r.player.platform === "chesscom" ? v + 300 : v;
}

export function MistakeBoard({ m, playerId, name, timeClass, scoutId, rating }: {
  m: Mistake; playerId: number; name: string; timeClass: string; scoutId?: string; rating?: number;
}) {
  // Stable object, so the board doesn't refetch on every parent render.
  const opponent = useMemo(() => ({ playerId, username: name, color: m.playerColor, timeClass }), [playerId, name, m.playerColor, timeClass]);
  const assistant = useMemo(() => ({ scoutId, rating }), [scoutId, rating]);
  return (
    <PlayBoard key={`${m.gameId}-${m.ply}`} initialFen={m.fen} orientation={m.playerColor === "white" ? "black" : "white"}
      opponent={opponent} assistant={assistant}
      hintArrows={[
        { startSquare: m.playedUci.slice(0, 2), endSquare: m.playedUci.slice(2, 4), color: RED },
        ...(m.bestUci ? [{ startSquare: m.bestUci.slice(0, 2), endSquare: m.bestUci.slice(2, 4), color: GREEN }] : []),
      ]} />
  );
}

export function Similar({ m, onOpen }: { m: Mistake; onOpen: (m: Mistake) => void }) {
  const [items, setItems] = useState<{ key: string; list: SimilarMistake[] } | null>(null);
  const key = `${m.gameId}-${m.ply}`;
  useEffect(() => {
    let live = true;
    api.similar(m.gameId, m.ply).then((r) => live && setItems({ key, list: r.similar })).catch(() => live && setItems({ key, list: [] }));
    return () => { live = false; };
  }, [m.gameId, m.ply, key]);
  const list = items?.key === key ? items.list : [];
  if (list.length === 0) return null;
  return (
    <div className="mt-5">
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">Similar mistakes of theirs</h3>
      <ul className="flex flex-wrap gap-2 text-sm">
        {list.map((s) => (
          <li key={`${s.gameId}-${s.ply}`}>
            <button onClick={() => onOpen(fromSimilar(s, m))} className="rounded-md bg-[#1d2d2e] px-3 py-2 text-left hover:bg-[#2a3c3b]">
              <span className={s.judgement === "blunder" ? "text-[#ff8a7a]" : "text-[#ffd27a]"}>{moveLabel(s.ply)}{s.played}</span>
              {s.best && <span className="text-[#8fb3aa]"> (best {s.best})</span>}
              <span className="block text-xs text-[#6f918a]">
                {Math.round(s.similarity * 100)}% similar{topTheme(s.missed) && ` · missed ${topTheme(s.missed)}`}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

const moveLabel = (ply: number) => `${Math.ceil(ply / 2)}${ply % 2 === 1 ? "." : "..."}`;

function topTheme(t: Record<string, number> | null): string | null {
  if (!t) return null;
  const best = Object.entries(t).sort((a, b) => b[1] - a[1])[0];
  return best && best[1] >= 0.5 ? best[0] : null;
}

function fromSimilar(s: SimilarMistake, like: Mistake): Mistake {
  return {
    ...like, gameId: s.gameId, ply: s.ply, fen: s.fen, played: s.played, playedUci: s.playedUci, best: s.best, bestUci: s.bestUci,
    judgement: s.judgement as Mistake["judgement"], gameUrl: s.gameUrl, moveNumber: moveLabel(s.ply),
    playerColor: s.fen.split(" ")[1] === "b" ? "black" : "white", opening: "", opponentRating: 0, clockSecs: undefined,
  };
}

export function PatternsView({ p, onPick, inReport }: { p: Patterns | null; onPick: (g: number, ply: number) => void; inReport: (g: number, ply: number) => boolean }) {
  // Reports saved before the pattern model existed have `patterns: []`.
  if (!p || Array.isArray(p) || !Array.isArray(p.headline)) return <p className="text-sm text-[#8fb3aa]">The pattern model has not processed this scout yet. It runs in the background after the report; refresh in a minute.</p>;
  if (p.mistakes < 3) return <p className="text-sm text-[#8fb3aa]">Too few mistakes to find patterns.</p>;
  const table = (title: string, rows: Patterns["missed"]) => (
    <div>
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">{title}</h3>
      {rows.length === 0 ? <p className="text-sm text-[#8fb3aa]">No clear pattern.</p> : (
        <ul className="flex flex-col gap-2.5 text-sm">
          {rows.map((t) => (
            <li key={t.theme} className="flex min-w-0 flex-col gap-1">
              <div className="flex min-w-0 items-center gap-2">
                <span className="min-w-0 flex-1 truncate capitalize">{t.label}</span>
                <span className="shrink-0 text-xs text-[#8fb3aa]">{t.count} of {p.mistakes}</span>
                {t.lift !== undefined && (
                  <span className={cn("shrink-0 text-xs", t.lift >= 1.5 ? "text-[#ffd27a]" : "text-[#8fb3aa]")}
                    title="How much more often than other scouted players">{t.lift.toFixed(1)}x</span>
                )}
                {t.examples.filter((e) => inReport(e.gameId, e.ply)).slice(0, 2).map((e, i) => (
                  <button key={i} onClick={() => onPick(e.gameId, e.ply)} className="shrink-0 rounded bg-[#20302f] px-1.5 text-xs hover:bg-[#2a3c3b]">see</button>
                ))}
              </div>
              <span className="h-1.5 overflow-hidden rounded-full bg-[#20302f]"><span className="block h-full bg-[#1dd5a0]" style={{ width: `${t.share * 100}%` }} /></span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
  return (
    <div className="flex flex-col gap-6">
      {p.headline.length > 0 && (
        <ul className="flex flex-col gap-2">{p.headline.map((h) => <li key={h} className="flex gap-3 rounded-lg bg-[#1d2d2e] px-4 py-3"><span className="text-[#1dd5a0]">▸</span>{h}</li>)}</ul>
      )}
      <div className="grid gap-8 md:grid-cols-2 [&>*]:min-w-0">
        {table("Tactics they missed", p.missed)}
        {table("Tactics they allowed", p.allowed)}
      </div>
      {p.clusters.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">Groups of similar mistakes</h3>
          <p className="mb-2 text-xs text-[#6f918a]">
            Mistakes grouped by how the positions look to the network. The groups overlap
            {p.silhouette != null && <> (silhouette {p.silhouette.toFixed(2)}; 1 would be fully separate)</>}, so read them as tendencies.
          </p>
          <div className="flex flex-wrap gap-2 text-sm">
            {p.clusters.map((c, i) => (
              <button key={i} onClick={() => c.examples[0] && onPick(c.examples[0].gameId, c.examples[0].ply)}
                className="rounded-lg bg-[#1d2d2e] px-3 py-2 text-left hover:bg-[#2a3c3b]">
                <span className="font-semibold">{c.size} mistakes</span> · {c.phase}
                {c.themes.length > 0 && <span className="block text-xs text-[#8fb3aa]">{c.themes.join(", ")}</span>}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
