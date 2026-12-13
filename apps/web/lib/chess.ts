import { Chess, type Move } from "chess.js";

/** The backend stores positions without move counters; chess.js wants six fields. */
export function fullFen(fen: string): string {
  const parts = fen.trim().split(/\s+/);
  while (parts.length < 4) parts.push("-");
  if (parts.length === 4) parts.push("0", "1");
  return parts.slice(0, 6).join(" ");
}

export function sideToMove(fen: string): "white" | "black" {
  return fen.split(" ")[1] === "b" ? "black" : "white";
}

/** Plays a UCI move (e7e8q) on a copy of the game; returns null if illegal. */
export function playUci(game: Chess, uci: string): Move | null {
  try {
    return game.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] ?? "q" });
  } catch {
    return null;
  }
}

/** Formats an engine score from White's view, e.g. +1.3 or #-4. */
export function formatEval(cp: number, mate?: number | null): string {
  if (mate !== undefined && mate !== null) return `#${mate}`;
  const v = cp / 100;
  return `${v > 0 ? "+" : ""}${v.toFixed(1)}`;
}

/** Win share for an eval bar (0..1, White's view), same curve as the backend. */
export function whiteShare(cp: number, mate?: number | null): number {
  if (mate !== undefined && mate !== null) return mate > 0 ? 1 : 0;
  const c = Math.max(-1000, Math.min(1000, cp));
  return 1 / (1 + Math.exp(-0.00368208 * c));
}

/** Picks one move from the opponent's book, weighted by how often they played it. */
export function sampleBook<T extends { count: number }>(moves: T[], rand = Math.random): T | null {
  const total = moves.reduce((s, m) => s + m.count, 0);
  if (total === 0) return null;
  let r = rand() * total;
  for (const m of moves) {
    r -= m.count;
    if (r < 0) return m;
  }
  return moves[moves.length - 1];
}

/** Rebuild history so repetition detection also works after board navigation. */
export function replayGame(initialFen: string, moves: readonly string[]): Chess {
  const game = new Chess(fullFen(initialFen));
  for (const move of moves) {
    if (!playUci(game, move)) throw new Error("The game history contains an illegal move.");
  }
  return game;
}
