"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import PrepPanel from "@/components/prep/prep-panel";
import PlayBoard from "@/components/board/play-board";
import { formatEval } from "@/lib/chess";
import type { Mistake, OpeningLine, Patterns, Priority, Report, SimilarMistake, WDL } from "@/lib/types";
import { cn } from "@/lib/utils";
import FollowButton from "@/components/watch/follow-button";

const RED = "rgba(235, 97, 80, 0.85)";
const GREEN = "rgba(29, 213, 160, 0.85)";

const pct = (x: number) => `${Math.round(x * 100)}%`;
const platformName = (p: string) => (p === "chesscom" ? "Chess.com" : p === "lichess" ? "Lichess" : "uploaded games");

export default function ReportView({ report: r, scoutId }: { report: Report; scoutId?: string }) {
  const [selected, setSelected] = useState<Mistake | null>(r.mistakes[0] ?? null);
  const name = r.player.username;
  const pick = (gameId: number, ply: number) => {
    const m = r.mistakes.find((x) => x.gameId === gameId && x.ply === ply);
    if (m) setSelected(m);
    document.getElementById("mistakes")?.scrollIntoView({ behavior: "smooth" });
  };
  const rating = r.player.ratings?.[r.timeClass];
  const boardHref = (color: "white" | "black") =>
    `/board?${new URLSearchParams({ player: String(r.player.id), name, color, tc: r.timeClass })}`;

  return (
    <main className="page-rise-in mx-auto flex w-full max-w-[1250px] flex-col gap-10 px-6 pb-20 md:px-12">
      <section className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-xs uppercase tracking-widest text-[#8fb3aa]">
            {platformName(r.player.platform)} · {r.timeClass} · {r.gamesAnalysed} games
            {r.from && r.to && <> · {new Date(r.from).toLocaleDateString()} to {new Date(r.to).toLocaleDateString()}</>}
          </p>
          <h1 className="font-[family-name:var(--font-display)] text-4xl font-extrabold tracking-tight md:text-5xl">
            {name}{rating ? <span className="ml-3 text-2xl text-[#8fb3aa]">{rating}</span> : null}
          </h1>
        </div>
        <div className="flex flex-wrap items-start gap-2 text-sm">
          {r.player.platform !== "upload" && <FollowButton playerId={r.player.id} timeClass={r.timeClass} />}
          <Link href={boardHref("white")} className="rounded-full bg-[#1dd5a0] px-4 py-2 font-semibold text-[#07272e] hover:bg-[#17c592]">Practise: they have White</Link>
          <Link href={boardHref("black")} className="rounded-full bg-[#20302f] px-4 py-2 font-semibold hover:bg-[#2a3c3b]">They have Black</Link>
        </div>
      </section>

      <section className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Score" value={pct(r.overall.score)} sub={`+${r.overall.wins} =${r.overall.draws} −${r.overall.losses}`} />
        <Stat label="As White" value={pct(r.asWhite.score)} sub={`${r.asWhite.games} games`} />
        <Stat label="As Black" value={pct(r.asBlack.score)} sub={`${r.asBlack.games} games`} />
        <Stat label="Accuracy" value={r.accuracy !== undefined ? `${r.accuracy}` : "–"} sub={`${r.gamesWithEval} games with evals`} />
        <Stat label="Opponents" value={r.avgOpponentRating ? `${r.avgOpponentRating}` : "–"} sub="average rating" />
      </section>

      {r.insights.length > 0 && (
        <Section title="What to know">
          <ul className="flex flex-col gap-2">
            {r.insights.map((s) => (
              <li key={s} className="flex gap-3 rounded-lg bg-[#1d2d2e] px-4 py-3"><span className="text-[#1dd5a0]">▸</span>{s}</li>
            ))}
          </ul>
        </Section>
      )}

      <div className="grid gap-8 md:grid-cols-2">
        <Section title="Steer into" hint="Lines they reach often and score badly in. Confidence comes from the Wilson interval on their score.">
          <PriorityList items={r.priorities} empty="No line with enough games where they score badly." />
        </Section>
        <Section title="Avoid" hint="Lines where they score well.">
          <PriorityList items={r.avoid} empty="No line with enough games where they score well." />
        </Section>
      </div>

      <div className="grid gap-8 md:grid-cols-2">
        <Section title="Openings as White"><OpeningTable rows={r.openingsAsWhite} /></Section>
        <Section title="Openings as Black"><OpeningTable rows={r.openingsAsBlack} /></Section>
      </div>

      <div className="grid gap-8 md:grid-cols-2">
        <Section title="First move as White">
          <ShareBars items={r.repertoire.firstMoveAsWhite.map((m) => ({ label: `1.${m.move}`, share: m.share, note: `${plural(m.games, "game")}, ${pct(m.score)} score` }))} />
        </Section>
        <Section title="Replies as Black">
          {Object.entries(r.repertoire.repliesAsBlack).sort((a, b) => total(b[1]) - total(a[1])).slice(0, 4).map(([w, replies]) => (
            <div key={w} className="mb-3">
              <p className="mb-1 text-xs text-[#8fb3aa]">After 1.{w}</p>
              <ShareBars items={replies.slice(0, 3).map((m) => ({ label: `1...${m.move}`, share: m.share, note: `${plural(m.games, "game")}, ${pct(m.score)} score` }))} />
            </div>
          ))}
        </Section>
      </div>

      <Section title="By phase" hint="Mistakes and blunders per 100 of their moves, and average move accuracy.">
        <div className="grid gap-3 md:grid-cols-3">
          {r.phases.map((p) => (
            <div key={p.phase} className="rounded-lg bg-[#1d2d2e] p-4">
              <p className="text-xs uppercase tracking-widest text-[#8fb3aa]">{p.phase}</p>
              <p className="mt-1 text-2xl font-bold">{p.errorsPer100}<span className="ml-1 text-sm font-normal text-[#8fb3aa]">errors / 100 moves</span></p>
              <p className="text-sm text-[#b9cfca]">accuracy {p.accuracy ?? "–"} · {p.blunders} blunders · {p.moves} moves</p>
            </div>
          ))}
        </div>
      </Section>

      <div className="grid gap-8 md:grid-cols-2">
        <Section title="Clock" hint="Under pressure = under 30 seconds or under 10% of the starting time.">
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <Fact k="Error rate under pressure" v={pct(r.clock.errorRateUnderPressure)} />
            <Fact k="Error rate otherwise" v={pct(r.clock.errorRateNormal)} />
            <Fact k="Games in time trouble" v={`${r.clock.gamesInTimeTrouble}`} />
            <Fact k="Losses on time" v={`${r.clock.lossesOnTime}`} />
          </dl>
        </Section>
        <Section title="Winning and losing positions" hint="Clearly winning or losing = an engine score of ±3 pawns after move 5.">
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <Fact k="Converted when winning" v={r.conversion.winningGames ? `${r.conversion.converted} of ${r.conversion.winningGames}` : "–"} />
            <Fact k="Saved when losing" v={r.conversion.losingGames ? `${r.conversion.saved} of ${r.conversion.losingGames}` : "–"} />
            {Object.entries(r.endings).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([k, v]) => <Fact key={k} k={`Ended by ${k}`} v={`${v}`} />)}
          </dl>
        </Section>
      </div>

      {scoutId && (
        <Section title="Prepare for the game" hint="Skewer drafts a plan from this report. You choose what to keep; each part is then written from the report's numbers.">
          <PrepPanel scoutId={scoutId} opponent={name} />
        </Section>
      )}

      <Section title="Patterns in their mistakes" hint="A network trained on 600,000 Lichess puzzles labels the tactic in each mistake: what they missed (before their move) and what they allowed (after it).">
        <PatternsView p={r.patterns} onPick={pick} inReport={(g, p) => r.mistakes.some((m) => m.gameId === g && m.ply === p)} />
      </Section>

      <Section id="mistakes" title="Their biggest mistakes" hint="Click one to open the position. Red is what they played, green is better. Then play it out against their moves.">
        <div className="flex flex-col gap-6 lg:flex-row">
          <ol className="flex max-h-[640px] w-full shrink-0 flex-col gap-1 overflow-y-auto pr-1 lg:w-[340px]">
            {r.mistakes.length === 0 && <li className="text-[#8fb3aa]">No mistakes found in the analysed games.</li>}
            {r.mistakes.map((m) => (
              <li key={`${m.gameId}-${m.ply}`}>
                <button onClick={() => setSelected(m)}
                  className={`w-full rounded-md px-3 py-2 text-left text-sm ${selected === m ? "bg-[#2a3c3b]" : "hover:bg-[#1d2d2e]"}`}>
                  <span className={m.judgement === "blunder" ? "text-[#ff8a7a]" : "text-[#ffd27a]"}>{m.moveNumber}{m.played}</span>
                  {m.best && <span className="text-[#8fb3aa]"> (best {m.best})</span>}
                  <span className="block text-xs text-[#6f918a]">
                    {m.phase} · {formatEval(m.evalBefore)} → {formatEval(m.evalAfter)}{m.clockSecs !== undefined && ` · ${fmtClock(m.clockSecs)} left`}
                  </span>
                </button>
              </li>
            ))}
          </ol>
          {selected && (
            <div className="flex-1">
              <p className="mb-3 text-sm text-[#b9cfca]">
                {selected.opening && `${selected.opening} · `}{name} had {selected.playerColor}
                {selected.opponentRating > 0 && ` against a ${selected.opponentRating}-rated player`} ·{" "}
                {selected.gameUrl && <a href={selected.gameUrl} target="_blank" rel="noreferrer" className="text-[#1dd5a0] hover:underline">open game</a>}
              </p>
              <MistakeBoard m={selected} playerId={r.player.id} name={name} timeClass={r.timeClass} scoutId={scoutId} rating={lichessRating(r)} />
              <Similar m={selected} onOpen={setSelected} />
            </div>
          )}
        </div>
      </Section>

      <p className="text-xs text-[#6f918a]">
        Report built {new Date(r.generatedAt).toLocaleString()}. Mistake = the move cost at least 20% winning chances, blunder = 30% (the Lichess thresholds). Numbers from fewer than 10 games are noisy.
      </p>
    </main>
  );
}

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
const total = (ms: { games: number }[]) => ms.reduce((s, m) => s + m.games, 0);

function fmtClock(s: number) {
  return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s}s`;
}

function Section({ id, title, hint, children }: { id?: string; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-6">
      <h2 className="font-[family-name:var(--font-display)] text-2xl font-extrabold tracking-tight">{title}</h2>
      {hint && <p className="mb-3 mt-1 text-xs text-[#6f918a]">{hint}</p>}
      <div className={hint ? "" : "mt-3"}>{children}</div>
    </section>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="rounded-lg bg-[#1d2d2e] p-4">
      <p className="text-xs uppercase tracking-widest text-[#8fb3aa]">{label}</p>
      <p className="mt-1 text-3xl font-bold">{value}</p>
      <p className="text-xs text-[#8fb3aa]">{sub}</p>
    </div>
  );
}

function Fact({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-lg bg-[#1d2d2e] px-3 py-2">
      <dt className="text-xs text-[#8fb3aa]">{k}</dt>
      <dd className="text-lg font-semibold">{v}</dd>
    </div>
  );
}

function PriorityList({ items, empty }: { items: Priority[]; empty: string }) {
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

function OpeningTable({ rows }: { rows: OpeningLine[] }) {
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

function ScoreCell({ r }: { r: WDL }) {
  const color = r.score >= 0.6 ? "text-[#1dd5a0]" : r.score < 0.4 ? "text-[#ff8a7a]" : "";
  return <span className={color} title={`+${r.wins} =${r.draws} −${r.losses}, likely ${pct(r.scoreLow)}–${pct(r.scoreHigh)}`}>{pct(r.score)}</span>;
}

function ShareBars({ items }: { items: { label: string; share: number; note: string }[] }) {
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
function lichessRating(r: Report): number | undefined {
  const v = r.player.ratings?.[r.timeClass];
  if (!v) return undefined;
  return r.player.platform === "chesscom" ? v + 300 : v;
}

function MistakeBoard({ m, playerId, name, timeClass, scoutId, rating }: {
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

function Similar({ m, onOpen }: { m: Mistake; onOpen: (m: Mistake) => void }) {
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

function PatternsView({ p, onPick, inReport }: { p: Patterns | null; onPick: (g: number, ply: number) => void; inReport: (g: number, ply: number) => boolean }) {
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
