"use client";

import { useMemo, useState } from "react";
import type { Mistake, Report } from "@/lib/types";
import { formatEval } from "@/lib/chess";
import { cn } from "@/lib/utils";
import { Badge, Empty, Panel, Segmented } from "@/components/ui/kit";
import { MistakeBoard, Similar, fmtClock, lichessRating } from "@/components/report/parts";
import { useTab } from "./workspace";

type Filter = { judgement: "all" | "blunder" | "mistake"; phase: "all" | "opening" | "middlegame" | "endgame"; colour: "all" | "white" | "black" };

const keyOf = (m: { gameId: number; ply: number }) => `${m.gameId}-${m.ply}`;

export default function MistakesLab({ report: r, scoutId }: { report: Report; scoutId: string }) {
  const [, go, params] = useTab();
  const [f, setF] = useState<Filter>({ judgement: "all", phase: "all", colour: "all" });
  const [showRefuted, setShowRefuted] = useState(false);
  const name = r.player.username;
  const refuted = useMemo(() => new Set((r.deep?.refuted ?? []).map(keyOf)), [r.deep]);
  const puzzles = useMemo(() => new Map((r.deep?.puzzles ?? []).map((p) => [p.id, p])), [r.deep]);
  // The deep check's verdict replaces the shallow one where it exists: severity,
  // scores and the better move all come from the deeper search.
  const checks = useMemo(() => new Map((r.deep?.checks ?? []).map((c) => [keyOf(c), c])), [r.deep]);
  const view = (m: Mistake): Mistake => {
    const c = checks.get(keyOf(m));
    if (!c || !c.confirmed) return m;
    return { ...m, judgement: c.judgement as Mistake["judgement"], evalBefore: c.evalBefore, evalAfter: c.evalAfter,
      winDrop: c.winDrop, best: c.best ?? m.best, bestUci: c.bestUci ?? m.bestUci };
  };

  const list = r.mistakes.map(view).filter((m) =>
    (f.judgement === "all" || m.judgement === f.judgement) && (f.phase === "all" || m.phase === f.phase) &&
    (f.colour === "all" || m.playerColor === f.colour) && (showRefuted || !refuted.has(keyOf(m))));
  const [extra, setExtra] = useState<Mistake | null>(null); // a similar mistake opened from outside the list
  const wanted = params.get("m");
  const selected = (extra && keyOf(extra) === wanted ? extra : null) ?? list.find((m) => keyOf(m) === wanted) ?? list[0] ?? null;
  const deepChecked = selected ? checks.has(keyOf(selected)) : false;
  const select = (m: Mistake) => go("mistakes", { m: keyOf(m) });
  const puzzle = selected ? puzzles.get(keyOf(selected)) : undefined;

  if (r.mistakes.length === 0) return <Empty>No mistakes or blunders were found in the scored moves of these games.</Empty>;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Severity" value={f.judgement} onChange={(judgement) => setF({ ...f, judgement })}
          options={[{ value: "all", label: "All" }, { value: "blunder", label: "Blunders" }, { value: "mistake", label: "Mistakes" }]} />
        <Segmented label="Phase" value={f.phase} onChange={(phase) => setF({ ...f, phase })}
          options={[{ value: "all", label: "Any phase" }, { value: "opening", label: "Opening" }, { value: "middlegame", label: "Middlegame" }, { value: "endgame", label: "Endgame" }]} />
        <Segmented label="Their colour" value={f.colour} onChange={(colour) => setF({ ...f, colour })}
          options={[{ value: "all", label: "Both colours" }, { value: "white", label: "As White" }, { value: "black", label: "As Black" }]} />
        {r.deep && r.deep.refuted.length > 0 && (
          <label className="flex items-center gap-2 text-xs text-soft">
            <input type="checkbox" checked={showRefuted} onChange={(e) => setShowRefuted(e.target.checked)} className="accent-mint" />
            show {r.deep.refuted.length} not confirmed at depth {r.deep.depth}
          </label>
        )}
      </div>
      <p className="text-xs text-muted">
        The {r.mistakes.length} largest drops in their winning chances across {r.gamesAnalysed} games{r.deep ? `, each searched again at depth ${r.deep.depth}` : ""}.
        Showing {list.length}.
      </p>

      <div className="flex flex-col gap-6 lg:flex-row">
        <ol className="flex max-h-[680px] w-full shrink-0 flex-col gap-1 overflow-y-auto pr-1 lg:w-[320px]" aria-label="Mistakes">
          {list.length === 0 && <li className="text-sm text-muted">Nothing matches these filters.</li>}
          {list.map((m) => {
            const k = keyOf(m);
            return (
              <li key={k}>
                <button onClick={() => select(m)} aria-current={selected && keyOf(selected) === k}
                  className={cn("w-full rounded-md px-3 py-2 text-left text-sm", selected && keyOf(selected) === k ? "bg-raised" : "hover:bg-panel")}>
                  <span className={m.judgement === "blunder" ? "text-loss" : "text-warn"}>{m.moveNumber}{m.played}</span>
                  {m.best && <span className="text-muted"> (best {m.best})</span>}
                  {refuted.has(k) && <Badge tone="neutral" title="Not a mistake at the deeper search">unconfirmed</Badge>}
                  {puzzles.has(k) && <span className="ml-1 text-xs text-mint" title="Training puzzle available">◆</span>}
                  <span className="tabular block text-xs text-faint">
                    {m.phase} · as {m.playerColor} · {formatEval(m.evalBefore)} → {formatEval(m.evalAfter)}
                    {m.clockSecs !== undefined && ` · ${fmtClock(m.clockSecs)} left`}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>

        {selected && (
          <div className="min-w-0 flex-1">
            <Panel className="mb-4">
              <p className="text-sm">
                <span className="text-muted">{selected.opening && `${selected.opening} · `}{name} had {selected.playerColor}
                  {selected.opponentRating > 0 && ` against a ${selected.opponentRating}-rated player`}. </span>
                {selected.gameUrl && <a href={selected.gameUrl} target="_blank" rel="noreferrer" className="text-mint hover:underline">Open the game ↗</a>}
              </p>
              <dl className="tabular mt-3 grid grid-cols-2 gap-2 text-sm md:grid-cols-4">
                <div><dt className="text-xs text-muted">Before their move</dt><dd className="font-semibold">{formatEval(selected.evalBefore)}</dd></div>
                <div><dt className="text-xs text-muted">They played</dt><dd className="font-semibold text-loss">{selected.moveNumber}{selected.played}</dd></div>
                <div><dt className="text-xs text-muted">After it</dt><dd className="font-semibold">{formatEval(selected.evalAfter)}</dd></div>
                <div><dt className="text-xs text-muted">Better was</dt><dd className="font-semibold text-win">{selected.best ?? "–"}</dd></div>
              </dl>
              <p className="mt-2 text-xs text-faint">
                Scores are from {name}&apos;s side, in pawns{deepChecked && r.deep ? `, from the depth-${r.deep.depth} search` : ", from the depth-12 scan"}.
                The board shows the position before the move: red is what they played, green the engine&apos;s choice.
              </p>
              {puzzle && (
                <div className="mt-3 rounded-lg border border-mint/30 bg-mint/5 p-3 text-sm">
                  <p>
                    <span className="font-semibold text-mint">How to punish it:</span>{" "}
                    {puzzle.solutions.map((s) => s.san).join(" or ")}
                    {puzzle.solutions[0].lineSan.length > 1 && <span className="text-soft">, e.g. {puzzle.solutions[0].lineSan.slice(0, 6).join(" ")}</span>}
                  </p>
                  <button onClick={() => go("training", { p: puzzle.id })} className="mt-2 rounded-md bg-mint px-3 py-1 text-xs font-semibold text-on-mint hover:bg-mint-strong">
                    Solve it yourself first
                  </button>
                </div>
              )}
            </Panel>
            <MistakeBoard m={selected} playerId={r.player.id} name={name} timeClass={r.timeClass} scoutId={scoutId} rating={lichessRating(r)} />
            <Similar m={selected} onOpen={(m) => { setExtra(m); select(m); }} />
          </div>
        )}
      </div>
    </div>
  );
}
