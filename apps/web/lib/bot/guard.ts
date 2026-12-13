import type { Chess } from "chess.js";

/**
 * Making the bot err like the player.
 *
 * The bot network says which moves the player is likely to choose, but it does
 * not calculate, so sampling from it alone blunders far more often than the
 * player does. The scout measures how often the player actually makes a
 * mistake (a move that loses at least 20% winning chances, the Lichess
 * threshold) in each game phase. The bot uses that rate:
 *
 *  - with probability = the player's error rate in this phase, it plays one of
 *    the player's likely moves that is a mistake (if there is one);
 *  - otherwise it plays one of the player's likely moves that is not a
 *    mistake, and only if none of those exist, the engine's move.
 *
 * Within each group the choice follows the bot's own probabilities, so the
 * moves stay the player's kind of moves.
 */

export type Phase = "opening" | "middlegame" | "endgame";
// The report uses -1..1 chances; candidate loss uses 0..1 score share.
export const MISTAKE_DROP = 0.1;

/** Same rule as the backend (chessx.PhaseOf). */
export function phaseOf(game: Chess): Phase {
  const values: Record<string, number> = { n: 3, b: 3, r: 5, q: 9 };
  let m = 0;
  for (const row of game.board()) for (const sq of row) if (sq) m += values[sq.type] ?? 0;
  const [, turn, , , , full] = game.fen().split(" ");
  const ply = (Number(full) - 1) * 2 + (turn === "b" ? 1 : 0) + 1;
  if (m <= 26) return "endgame";
  if (ply <= 20 && m >= 52) return "opening";
  return "middlegame";
}

export type Candidate = { uci: string; san: string; p: number; loss: number };
export type Pick = { move: Candidate; kind: "mistake" | "sound" } | { move: null; kind: "engine" };

function weighted(c: Candidate[], temperature: number, rand: () => number): Candidate {
  const t = temperature > 0 ? temperature : 1;
  const w = c.map((x) => Math.pow(Math.max(x.p, 1e-9), 1 / t));
  let r = rand() * w.reduce((a, b) => a + b, 0);
  for (let i = 0; i < c.length; i++) {
    r -= w[i];
    if (r < 0) return c[i];
  }
  return c[c.length - 1];
}

export function pickHumanMove(cands: Candidate[], errorRate: number, temperature: number, rand = Math.random): Pick {
  const mistakes = cands.filter((c) => c.loss >= MISTAKE_DROP);
  const sound = cands.filter((c) => c.loss < MISTAKE_DROP);
  if (mistakes.length > 0 && rand() < errorRate) return { move: weighted(mistakes, temperature, rand), kind: "mistake" };
  if (sound.length > 0) return { move: weighted(sound, temperature, rand), kind: "sound" };
  return { move: null, kind: "engine" };
}
