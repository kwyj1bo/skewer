"use client";

import { Chess } from "chess.js";
import { useMemo, useState } from "react";
import { Chessboard, type Arrow } from "react-chessboard";
import { api } from "@/lib/api";
import { ARROW_GOOD, BOARD_SQUARES } from "@/lib/board-theme";
import { fullFen, playUci } from "@/lib/chess";
import { judgeBySearch, judgeKnown, puzzlesToPGN, winPct, type Verdict } from "@/lib/puzzle";
import type { DeepState, Puzzle, Report } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Badge, Empty, Panel, Segmented, Skeleton } from "@/components/ui/kit";
import { useTab } from "./workspace";

// "first": solved on the first attempt; "solved": solved after a miss;
// "missed": not solved yet. First-try success is what predicts the game.
type Status = "first" | "solved" | "missed";
type Progress = Record<string, Status>;
type Difficulty = "all" | Puzzle["difficulty"];

const storeKey = (playerId: number) => `skewer:training:${playerId}`;

function useProgress(playerId: number): [Progress, (id: string, v: "solved" | "missed") => void] {
  // The workspace renders only in the browser (after the scout loads), so
  // reading storage in the initializer is safe.
  const [p, setP] = useState<Progress>(() => {
    try {
      return JSON.parse(localStorage.getItem(storeKey(playerId)) ?? "{}");
    } catch {
      return {}; // storage blocked or corrupt: start fresh
    }
  });
  const mark = (id: string, v: "solved" | "missed") => setP((prev) => {
    const was = prev[id];
    if (was === "first" || was === "solved") return prev; // solved stays solved
    const now: Status = v === "missed" ? "missed" : was === "missed" ? "solved" : "first";
    const next = { ...prev, [id]: now };
    try { localStorage.setItem(storeKey(playerId), JSON.stringify(next)); } catch { /* ignore */ }
    return next;
  });
  return [p, mark];
}

export default function Training({ report: r, deep, onRetry }: { report: Report; deep: DeepState; onRetry: () => void }) {
  const [, go, params] = useTab();
  const [difficulty, setDifficulty] = useState<Difficulty>("all");
  const [progress, mark] = useProgress(r.player.id);
  // Without ?p= the first unsolved puzzle is shown. It is fixed when the tab
  // opens: marking it solved must not swap it for the next one mid-feedback.
  const [pinned] = useState(() => r.deep?.puzzles.find((p) => !progress[p.id])?.id);
  const name = r.player.username;

  if (!r.deep && deep === "failed") {
    return (
      <Panel title="The deep check failed">
        <p className="mb-3 text-sm text-soft">Stockfish could not finish searching {name}&apos;s mistakes again, so there are no puzzles yet.</p>
        <button onClick={onRetry} className="rounded-md bg-mint px-3 py-1.5 text-sm font-semibold text-on-mint hover:bg-mint-strong">Try again</button>
      </Panel>
    );
  }
  if (!r.deep && deep === "off") {
    return <Empty>The deep check is turned off on this server (DEEP_DEPTH=0), so this report has no puzzles.</Empty>;
  }
  if (!r.deep) {
    return (
      <Panel title="Preparing puzzles">
        <p className="mb-3 text-sm text-soft">Stockfish is searching {name}&apos;s biggest mistakes again, deeper, to build puzzles. This takes about a minute.</p>
        <Skeleton className="h-64 max-w-[460px]" />
      </Panel>
    );
  }
  const all = r.deep.puzzles;
  if (all.length === 0) {
    return <Empty>None of the confirmed mistakes left a clearly winning reply, so there are no puzzles for this report.</Empty>;
  }
  const list = all.filter((p) => difficulty === "all" || p.difficulty === difficulty);
  const solved = all.filter((p) => progress[p.id] === "solved" || progress[p.id] === "first").length;
  const firstTry = all.filter((p) => progress[p.id] === "first").length;
  if (list.length === 0) {
    return (
      <div className="flex flex-col gap-4">
        <Segmented label="Difficulty" value={difficulty} onChange={setDifficulty}
          options={[{ value: "all", label: "All" }, { value: "easy", label: "Easy" }, { value: "medium", label: "Medium" }, { value: "hard", label: "Hard" }]} />
        <Empty>No {difficulty} puzzles in this report.</Empty>
      </div>
    );
  }
  // The selection must belong to the filtered list; otherwise show its first puzzle.
  const current = list.find((p) => p.id === (params.get("p") ?? pinned)) ?? list[0];
  const idx = list.indexOf(current);
  const next = list[(idx + 1) % list.length];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented label="Difficulty" value={difficulty} onChange={setDifficulty}
          options={[{ value: "all", label: "All" }, { value: "easy", label: "Easy" }, { value: "medium", label: "Medium" }, { value: "hard", label: "Hard" }]} />
        <div className="flex items-center gap-3">
          <p className="tabular text-sm text-soft">{solved} of {all.length} solved{solved > 0 && <span className="text-faint"> · {firstTry} first try</span>}</p>
          <button onClick={() => download(`skewer-puzzles-${name}.pgn`, puzzlesToPGN(list, name))}
            className="rounded-md border border-line px-3 py-1 text-xs font-semibold text-soft hover:text-fg">PGN</button>
        </div>
      </div>
      <p className="text-xs text-muted">
        Each puzzle is a real position right after one of {name}&apos;s mistakes, confirmed at depth {r.deep.depth}. You play the side that
        could punish it. Every move that keeps nearly the best winning chances counts as correct, not just the engine&apos;s first choice.
      </p>
      <PuzzleView key={current.id} p={current} name={name} onResult={(v) => mark(current.id, v)}
        onNext={next && next !== current ? () => go("training", { p: next.id }) : undefined} status={progress[current.id]} />
      <div className="flex flex-wrap gap-1.5" aria-label="All puzzles">
        {list.map((p, i) => (
          <button key={p.id} onClick={() => go("training", { p: p.id })} title={`${p.moveNumber}${p.theirMove} · ${p.difficulty}`}
            className={cn("tabular h-8 w-8 rounded-md text-xs font-semibold",
              p.id === current.id ? "bg-mint text-on-mint" : progress[p.id] === "first" ? "bg-win/30 text-win" : progress[p.id] === "solved" ? "bg-win/10 text-win" : progress[p.id] === "missed" ? "bg-loss/20 text-loss" : "bg-raised text-soft hover:bg-line")}>
            {i + 1}
          </button>
        ))}
      </div>
    </div>
  );
}

type Phase =
  | { kind: "solving"; hint: number }
  | { kind: "promoting"; from: string; to: string; hint: number }
  | { kind: "checking" }
  | { kind: "done"; verdict: Verdict; revealed: boolean };

const PROMOTIONS = [{ p: "q", label: "Queen" }, { p: "r", label: "Rook" }, { p: "b", label: "Bishop" }, { p: "n", label: "Knight" }] as const;

function PuzzleView({ p, name, onResult, onNext, status }: {
  p: Puzzle; name: string; onResult: (v: "solved" | "missed") => void; onNext?: () => void; status?: Status;
}) {
  const start = useMemo(() => fullFen(p.fen), [p.fen]);
  const [fen, setFen] = useState(start);
  const [phase, setPhase] = useState<Phase>({ kind: "solving", hint: 0 });
  const [lineStep, setLineStep] = useState(0);
  const best = p.solutions[0];

  const attempt = (from: string, to: string, promotion?: string): boolean => {
    if (phase.kind !== "solving" && phase.kind !== "promoting") return false;
    const g = new Chess(start);
    // A pawn reaching the last rank: ask which piece (underpromotion can be the only win).
    if (!promotion && g.moves({ verbose: true }).some((m) => m.from === from && m.to === to && m.promotion)) {
      setPhase({ kind: "promoting", from, to, hint: phase.kind === "solving" ? phase.hint : 0 });
      return false;
    }
    const mv = playUci(g, from + to + (promotion ?? ""));
    if (!mv) return false;
    setFen(g.fen());
    const uci = mv.from + mv.to + (mv.promotion ?? "");
    const known = judgeKnown(p, uci);
    if (known.kind !== "unknown") {
      finish(known);
      return true;
    }
    setPhase({ kind: "checking" });
    api.analyse(g.fen(), 1, 800)
      .then((res) => {
        const l = res.lines[0];
        if (!l) {
          // No legal reply: the move ended the game. Mate is a solution, stalemate is not.
          finish(g.isCheckmate() ? { kind: "solution", san: mv.san, also: [] } : { kind: "miss", san: mv.san, chances: 0, best: best.chances });
          return;
        }
        finish(judgeBySearch(p, mv.san, l.cp, l.mate));
      })
      .catch(() => {
        setFen(start);
        setPhase({ kind: "solving", hint: 0 });
      });
    return true;
  };

  const finish = (v: Verdict) => {
    setPhase({ kind: "done", verdict: v, revealed: v.kind === "solution" });
    onResult(v.kind === "solution" ? "solved" : "missed");
  };

  const retry = () => { setFen(start); setPhase({ kind: "solving", hint: 0 }); setLineStep(0); };
  const reveal = () => { setPhase({ kind: "done", verdict: { kind: "miss", san: "", chances: 0, best: best.chances }, revealed: true }); onResult("missed"); };

  // Step through the best line after solving.
  const lineFen = useMemo(() => {
    if (phase.kind !== "done" || !phase.revealed || lineStep === 0) return null;
    const g = new Chess(start);
    for (const u of best.lineUci.slice(0, lineStep)) if (!playUci(g, u)) break;
    return g.fen();
  }, [phase, lineStep, start, best]);

  const hintSquare = phase.kind === "solving" && phase.hint >= 1 ? best.uci.slice(0, 2) : null;
  const squareStyles: Record<string, React.CSSProperties> = {
    [p.theirUci.slice(0, 2)]: { background: "rgba(255, 214, 90, 0.35)" },
    [p.theirUci.slice(2, 4)]: { background: "rgba(255, 214, 90, 0.45)" },
  };
  if (hintSquare) squareStyles[hintSquare] = { background: "rgba(29, 213, 160, 0.55)" };
  const arrows: Arrow[] = phase.kind === "done" && phase.revealed && lineStep === 0
    ? p.solutions.map((s) => ({ startSquare: s.uci.slice(0, 2), endSquare: s.uci.slice(2, 4), color: ARROW_GOOD })) : [];

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,480px)_minmax(0,1fr)]">
      <div className="flex flex-col gap-2">
        <div className="aspect-square w-full overflow-hidden rounded-lg">
          <Chessboard options={{
            id: `puzzle-${p.id}`, position: lineFen ?? (phase.kind === "done" && phase.revealed && phase.verdict.kind !== "solution" ? start : fen),
            boardOrientation: p.solverColor, arrows, squareStyles, ...BOARD_SQUARES,
            allowDragging: phase.kind === "solving",
            canDragPiece: ({ piece }) => piece.pieceType[0] === (p.solverColor === "white" ? "w" : "b"),
            onPieceDrop: ({ sourceSquare, targetSquare }) => !!targetSquare && attempt(sourceSquare, targetSquare),
          }} />
        </div>
        {phase.kind === "done" && phase.revealed && best.lineSan.length > 1 && (
          <div className="flex items-center gap-2 text-sm">
            <button onClick={() => setLineStep(Math.max(0, lineStep - 1))} disabled={lineStep === 0} className="rounded-md bg-raised px-3 py-1 disabled:opacity-40" aria-label="Previous move">←</button>
            <button onClick={() => setLineStep(Math.min(best.lineUci.length, lineStep + 1))} disabled={lineStep >= best.lineUci.length} className="rounded-md bg-raised px-3 py-1 disabled:opacity-40" aria-label="Next move">→</button>
            <span className="text-xs text-muted">step through the engine line ({lineStep}/{best.lineUci.length})</span>
          </div>
        )}
      </div>

      <Panel title={`${p.solverColor === "white" ? "White" : "Black"} to move`}
        aside={<div className="flex gap-1.5"><Badge tone={p.difficulty === "hard" ? "bad" : p.difficulty === "medium" ? "warn" : "good"}>{p.difficulty}</Badge>{status && <Badge tone={status === "missed" ? "bad" : "good"}>{status === "first" ? "solved first try" : status}</Badge>}</div>}>
        <p className="text-sm text-soft">
          {name} just played <span className="font-semibold text-loss">{p.moveNumber}{p.theirMove}</span> ({p.phase}{p.opening ? `, ${p.opening}` : ""}).
          It cost them about {Math.round(p.winDrop * 50)} points of win percentage. Find the move that punishes it.
        </p>

        {phase.kind === "solving" && (
          <div className="mt-4 flex flex-wrap gap-2 text-sm">
            <button onClick={() => setPhase({ kind: "solving", hint: phase.hint + 1 })} disabled={phase.hint >= 2}
              className="rounded-md bg-raised px-3 py-1.5 font-semibold disabled:opacity-40">{phase.hint === 0 ? "Hint" : "Another hint"}</button>
            <button onClick={reveal} className="rounded-md px-3 py-1.5 text-muted hover:text-fg">Show the answer</button>
          </div>
        )}
        {phase.kind === "solving" && phase.hint >= 1 && (
          <p className="mt-3 text-sm text-soft">
            The highlighted piece moves.
            {phase.hint >= 2 && <> {best.check ? "The move gives check." : best.capture ? "The move captures." : "It is a quiet move: no capture, no check."}{p.solutions.length > 1 && ` ${p.solutions.length} moves work.`}</>}
          </p>
        )}
        {phase.kind === "promoting" && (
          <div className="mt-4 flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Promote to">
            <span className="text-soft">Promote to:</span>
            {PROMOTIONS.map((x) => (
              <button key={x.p} onClick={() => attempt(phase.from, phase.to, x.p)} className="rounded-md bg-raised px-3 py-1.5 font-semibold hover:bg-line">{x.label}</button>
            ))}
            <button onClick={() => setPhase({ kind: "solving", hint: phase.hint })} className="px-2 text-muted hover:text-fg">Cancel</button>
          </div>
        )}
        {phase.kind === "checking" && <p className="mt-4 text-sm text-soft">Checking your move with Stockfish…</p>}

        {phase.kind === "done" && (
          <div className="mt-4 flex flex-col gap-3 text-sm">
            {phase.verdict.kind === "solution" && (
              <p className="rounded-lg bg-win/10 px-3 py-2 text-win">
                Correct: {phase.verdict.san}.{phase.verdict.also.length > 0 && <span className="text-soft"> Also good: {phase.verdict.also.join(", ")}.</span>}
              </p>
            )}
            {phase.verdict.kind === "miss" && phase.verdict.san && (
              <p className="rounded-lg bg-loss/10 px-3 py-2 text-loss">
                {phase.verdict.san} lets them off: about {winPct(phase.verdict.chances)}% win chance, against {winPct(phase.verdict.best)}% with the best move.
              </p>
            )}
            {phase.revealed && (
              <p className="text-soft">
                Best: <span className="font-semibold text-fg">{p.solutions.map((s) => s.san).join(" or ")}</span>
                {best.lineSan.length > 1 && <span className="text-muted"> — {best.lineSan.slice(0, 8).join(" ")}</span>}
                <span className="text-faint"> ({best.mate !== undefined ? `mate in ${Math.abs(best.mate)}` : `${best.cp > 0 ? "+" : ""}${(best.cp / 100).toFixed(1)}`} for you)</span>
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              {!phase.revealed && <button onClick={retry} className="rounded-md bg-raised px-3 py-1.5 font-semibold">Try again</button>}
              {!phase.revealed && <button onClick={() => setPhase({ ...phase, revealed: true })} className="rounded-md px-3 py-1.5 text-muted hover:text-fg">Show the answer</button>}
              {onNext && <button onClick={onNext} className="rounded-md bg-mint px-3 py-1.5 font-semibold text-on-mint hover:bg-mint-strong">Next puzzle</button>}
              {p.gameUrl && <a href={p.gameUrl} target="_blank" rel="noreferrer" className="px-3 py-1.5 text-mint hover:underline">Open the game ↗</a>}
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}

function download(filename: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/x-chess-pgn" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}
