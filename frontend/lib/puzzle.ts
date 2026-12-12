// Judging answers to training puzzles. The backend (scout/deep.go) lists every
// engine line within SOLUTION_MARGIN of the best as a solution; any other move
// is judged by a fresh search with the same margin, so a puzzle never insists
// on one move when several are just as good.
import type { Puzzle } from "./types";

export const SOLUTION_MARGIN = 0.1; // keep in sync with scout.SolutionMargin

/** Lichess's winning-chances curve on [-1, 1], White's view; mates clamp to ±1000 cp like the backend. */
export function winningChances(cp: number, mate?: number | null): number {
  const c = mate !== undefined && mate !== null ? (mate > 0 ? 1000 : -1000) : Math.max(-1000, Math.min(1000, cp));
  return 2 / (1 + Math.exp(-0.00368208 * c)) - 1;
}

export type Verdict =
  | { kind: "solution"; san: string; also: string[] }
  | { kind: "miss"; san: string; chances: number; best: number }
  | { kind: "unknown" }; // not in the precomputed lines: ask the engine

const sameMove = (a: string, b: string) => a.slice(0, 4) === b.slice(0, 4) && (a[4] ?? "q") === (b[4] ?? "q");

/** Judges a move from the precomputed lines alone. */
export function judgeKnown(p: Puzzle, uci: string): Verdict {
  const sol = p.solutions.find((s) => sameMove(s.uci, uci));
  if (sol) return { kind: "solution", san: sol.san, also: p.solutions.filter((s) => s !== sol).map((s) => s.san) };
  const other = p.others.find((s) => sameMove(s.uci, uci));
  if (other) return { kind: "miss", san: other.san, chances: other.chances, best: p.solutions[0].chances };
  return { kind: "unknown" };
}

/**
 * Judges a move from a fresh search of the position after it. The score is
 * White's view of the position with the opponent to move.
 */
export function judgeBySearch(p: Puzzle, san: string, cpWhite: number, mate?: number | null): Verdict {
  let chances = winningChances(cpWhite, mate);
  if (p.solverColor === "black") chances = -chances;
  const best = p.solutions[0].chances;
  if (best - chances <= SOLUTION_MARGIN) return { kind: "solution", san, also: p.solutions.map((s) => s.san) };
  return { kind: "miss", san, chances, best };
}

/** Win percentage (0..100) for display, from winning chances. */
export const winPct = (chances: number) => Math.round(50 + 50 * chances);
