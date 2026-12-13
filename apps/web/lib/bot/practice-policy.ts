import { Chess, type Move } from "chess.js";
import { playUci } from "../chess";
import type { EngineLine, QualityCalibration } from "../types";
import { phaseOf } from "./guard";
import { qualityProbabilities } from "./quality-policy";

export type Preference = { uci: string; p: number };
export type PracticeChoice = {
  uci: string; san: string; source: "model" | "engine" | "rules";
  corrected: boolean; searched: boolean; depth?: number;
};
export type PracticeAnalysis = (
  fen: string, multiPv: number, moveTimeMs: number, signal?: AbortSignal, searchMoves?: string[], nodes?: number,
) => Promise<{ lines: EngineLine[]; engineVersion?: string }>;
type Options = { analyse: PracticeAnalysis; budgetMs?: number; temperature?: number; rand?: () => number; signal?: AbortSignal; calibration?: QualityCalibration };
type Scored = { move: Move; line: EngineLine; draw: boolean };

/** The model supplies style; bounded root searches reject tactical outliers. */
export async function choosePracticeMove(game: Chess, preferences: Preference[], options: Options): Promise<PracticeChoice> {
  options.signal?.throwIfAborted();
  const calibration = options.calibration;
  if (calibration && (calibration.version !== 1 || calibration.policyVersion !== "quality-v1"
    || !["ready", "limited"].includes(calibration.status) || !calibration.engine || !calibration.parameters
    || !Number.isFinite(calibration.parameters.penalty) || calibration.parameters.penalty < 0 || calibration.parameters.penalty > 64)) {
    throw new Error("The opponent calibration is unavailable or incompatible.");
  }
  const legal = game.moves({ verbose: true });
  if (!legal.length) throw new Error("No legal replies remain.");
  const probs = new Map(preferences.filter((p) => Number.isFinite(p.p) && p.p > 0).map((p) => [p.uci, p.p]));
  const mates = legal.filter((move) => afterMove(game, move.lan, false).isCheckmate());
  if (mates.length) {
    const move = weighted(mates, probs, options);
    return { uci: move.lan, san: move.san, source: "rules", corrected: preferences[0]?.uci !== move.lan, searched: false };
  }
  const budget = Math.max(600, Math.min(4000, options.budgetMs ?? 2400));
  const root = await options.analyse(game.fen(), 3, calibration ? 3000 : Math.round(budget * 0.4), options.signal, undefined, calibration?.engine?.rootNodes);
  if (calibration && root.engineVersion !== calibration.engine!.name) throw new Error("The engine changed. Recalibrate this opponent before playing.");
  options.signal?.throwIfAborted();
  const rootChoices = scoreLines(game, root.lines);
  if (!rootChoices.length) throw new Error("Stockfish returned no verified replies. Retry the move.");
  const rootBest = bestLine(rootChoices, game.turn());
  // Never turn a verified win into an immediate draw, including repetitions.
  const winning = value(rootBest.line, game.turn()) > 100;
  const preferred = legal.filter((m) => probs.has(m.lan))
    .sort((a, b) => probs.get(b.lan)! - probs.get(a.lan)!)
    .filter((m) => !winning || !afterMove(game, m.lan).isDraw())
    .slice(0, 8);
  let predicted: Scored[] = [];
  if (preferred.length) {
    const moves = preferred.map((m) => m.lan);
    const checked = await options.analyse(game.fen(), moves.length, calibration ? 3000 : Math.round(budget * 0.6), options.signal, moves, calibration?.engine?.candidateNodes);
    if (calibration && checked.engineVersion !== calibration.engine!.name) throw new Error("The engine changed. Recalibrate this opponent before playing.");
    options.signal?.throwIfAborted();
    predicted = scoreLines(game, checked.lines.filter((l) => moves.includes(l.move)));
  }
  const all = [...rootChoices, ...predicted];
  if (calibration) return calibratedChoice(game, all, predicted, probs, calibration, options);
  const best = bestLine(all, game.turn());
  const sound = (c: Scored) => acceptable(c, best, game.turn());
  const modelPool = predicted.filter(sound);
  const pool = modelPool.length ? modelPool : rootChoices.filter(sound);
  if (!pool.length) throw new Error("No safe continuation was verified. Retry with a larger search budget.");
  const chosen = weighted(pool.map((c) => c.move), probs, options);
  const selected = pool.find((c) => c.move.lan === chosen.lan)!;
  return {
    uci: chosen.lan, san: chosen.san, source: modelPool.length ? "model" : "engine",
    corrected: preferences[0]?.uci !== chosen.lan, searched: true, depth: selected.line.depth,
  };
}

function calibratedChoice(game: Chess, all: Scored[], predicted: Scored[], probs: Map<string, number>, calibration: QualityCalibration, options: Options): PracticeChoice {
  const byMove = new Map<string, Scored>();
  for (const candidate of all) {
    const previous = byMove.get(candidate.move.lan);
    // A wider, shallower MultiPV search cannot refute an already verified mate.
    if (previous && value(previous.line, game.turn()) > 90000
      && value(previous.line, game.turn()) > value(candidate.line, game.turn())) continue;
    byMove.set(candidate.move.lan, candidate);
  }
  const unique = [...byMove.values()];
  const best = bestLine(unique, game.turn());
  const winningMate = value(best.line, game.turn()) > 90000;
  const pool = unique.filter((c) => (!c.draw || value(best.line, game.turn()) <= 100)
    && (!winningMate || value(c.line, game.turn()) >= value(best.line, game.turn())));
  if (!pool.length) throw new Error("No calibrated continuation was verified.");
  const phasePenalty = calibration.phases?.[phaseOf(game)]?.penalty;
  const penalty = Number.isFinite(phasePenalty) && phasePenalty! >= 0 && phasePenalty! <= 64 ? phasePenalty! : calibration.parameters!.penalty;
  const weights = qualityProbabilities(pool.map((c) => ({
    p: probs.get(c.move.lan) ?? 1e-12,
    cp: game.turn() === "w" ? c.line.cp : -c.line.cp,
  })), options.temperature ?? 1, penalty);
  let draw = (options.rand ?? Math.random)();
  let selected = pool[pool.length - 1];
  for (let i = 0; i < pool.length; i++) {
    draw -= weights[i];
    if (draw < 0) { selected = pool[i]; break; }
  }
  return { uci: selected.move.lan, san: selected.move.san,
    source: predicted.some((c) => c.move.lan === selected.move.lan) ? "model" : "engine",
    corrected: preferencesFirst(probs) !== selected.move.lan, searched: true, depth: selected.line.depth };
}

function preferencesFirst(probs: Map<string, number>): string | undefined {
  return [...probs].sort((a, b) => b[1] - a[1])[0]?.[0];
}

function acceptable(candidate: Scored, best: Scored, turn: "w" | "b"): boolean {
  const bestValue = value(best.line, turn);
  const candidateValue = value(candidate.line, turn);
  if (candidate.draw && bestValue > 100) return false;
  // Preserve forced mates and favor conversion over drifting through winning positions.
  if (bestValue > 90000) return candidateValue >= bestValue;
  return candidateValue >= bestValue - 100;
}

function scoreLines(game: Chess, lines: EngineLine[]): Scored[] {
  const legal = new Map(game.moves({ verbose: true }).map((move) => [move.lan, move]));
  return lines.flatMap((line) => {
    const move = legal.get(line.move);
    if (!move || !Number.isFinite(line.cp) || (line.mate != null && !Number.isFinite(line.mate))) return [];
    const after = afterMove(game, move.lan);
    const draw = after.isDraw();
    // A real drawn board is zero, regardless of an engine line's stale score.
    return [{ move, draw, line: draw ? { ...line, cp: 0, mate: undefined } : line }];
  });
}

function value(line: EngineLine, turn: "w" | "b"): number {
  const score = line.mate == null ? line.cp : Math.sign(line.mate) * (100000 - Math.min(999, Math.abs(line.mate)) * 100);
  return turn === "w" ? score : -score;
}

function bestLine(choices: Scored[], turn: "w" | "b"): Scored {
  return choices.reduce((best, candidate) => value(candidate.line, turn) > value(best.line, turn) ? candidate : best);
}

function afterMove(game: Chess, uci: string, withHistory = true): Chess {
  const copy = new Chess(game.fen());
  if (withHistory && game.history().length) copy.loadPgn(game.pgn());
  if (!playUci(copy, uci)) throw new Error("The proposed reply is not legal.");
  return copy;
}

function weighted(moves: Move[], probabilities: Map<string, number>, options: Options): Move {
  const temperature = Math.max(0.1, Math.min(2, options.temperature ?? 1));
  // Log weights retain variety even when the network assigns tiny probabilities.
  const logits = moves.map((move) => Math.log(Math.max(1e-12, probabilities.get(move.lan) ?? 1e-12)) / temperature);
  const max = Math.max(...logits);
  const weights = logits.map((logit) => Math.exp(logit - max));
  let draw = (options.rand ?? Math.random)() * weights.reduce((a, b) => a + b, 0);
  for (let i = 0; i < moves.length; i++) {
    draw -= weights[i];
    if (draw < 0) return moves[i];
  }
  return moves[moves.length - 1];
}
