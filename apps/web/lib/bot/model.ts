// Runs Skewer's move-prediction networks in the browser with onnxruntime-web.
// A model gives, for a position, the probability that a player of a given
// rating (or one specific player, for personal models) picks each legal
// move, plus the chances that they win, draw or lose from here.
import type { Chess, Move } from "chess.js";
import { encodePlanes, legalMoves, N_MOVES, N_PLANES } from "./encoding";
import { encodeMaiaHistory, maiaLegalMoves, MAIA_MOVES, MAIA_TOKEN_SIZE } from "./maia-encoding";

type Ort = typeof import("onnxruntime-web/wasm");
type Session = import("onnxruntime-web/wasm").InferenceSession;

let ortPromise: Promise<Ort> | null = null;
const sessions = new Map<string, Promise<Session>>();
const active = new Map<string, number>();

async function runtime(): Promise<Ort> {
  ortPromise ??= import("onnxruntime-web/wasm").then((ort) => {
    ort.env.wasm.wasmPaths = "/ort/";
    ort.env.wasm.numThreads = 1; // works without cross-origin isolation
    return ort;
  });
  return ortPromise;
}

export function loadModel(url: string): Promise<Session> {
  let s = sessions.get(url);
  if (!s) {
    s = runtime().then((ort) => ort.InferenceSession.create(url, { executionProviders: ["wasm"] }));
    s.catch(() => sessions.delete(url));
    sessions.set(url, s);
  } else {
    sessions.delete(url);
    sessions.set(url, s);
  }
  return s;
}

export type MoveProb = { move: Move; p: number };
export type Prediction = { moves: MoveProb[]; wdl: [number, number, number] }; // mover's view: loss, draw, win

export type RatingConditioning = { selfElo: number; opponentElo: number };

export async function predict(url: string, game: Chess, ratings?: RatingConditioning): Promise<Prediction> {
  active.set(url, (active.get(url) ?? 0) + 1);
  try {
    const [ort, session] = await Promise.all([runtime(), loadModel(url)]);
    return await infer(ort, session, game, ratings);
  } finally {
    active.set(url, (active.get(url) ?? 1) - 1);
    for (const [key, session] of sessions) {
      if (sessions.size <= 2) break;
      if (active.get(key)) continue;
      sessions.delete(key);
      active.delete(key);
      void session.then((loaded) => loaded.release()).catch(() => {});
    }
  }
}

async function infer(ort: Ort, session: Session, game: Chess, ratings?: RatingConditioning): Promise<Prediction> {
  if (session.inputNames.includes("tokens")) {
    if (!ratings || ![ratings.selfElo, ratings.opponentElo].every((r) => Number.isInteger(r) && r > 0 && r <= 5000)) {
      throw new Error("Maia-3 requires valid player and opponent ratings.");
    }
    const out = await session.run({
      tokens: new ort.Tensor("float32", encodeMaiaHistory(game), [1, 64, MAIA_TOKEN_SIZE]),
      self_elos: new ort.Tensor("int64", BigInt64Array.from([BigInt(ratings.selfElo)]), [1]),
      opponent_elos: new ort.Tensor("int64", BigInt64Array.from([BigInt(ratings.opponentElo)]), [1]),
    });
    return fromLogits(out.policy.data as Float32Array, out.wdl.data as Float32Array, maiaLegalMoves(game), MAIA_MOVES);
  }
  const input = new ort.Tensor("float32", encodePlanes(game), [1, N_PLANES, 8, 8]);
  const out = await session.run({ planes: input });
  return fromLogits(out.policy.data as Float32Array, out.wdl.data as Float32Array, legalMoves(game));
}

/** Softmax over legal moves only; exported for tests. */
export function fromLogits(policy: Float32Array, wdl: Float32Array, legal: Map<number, Move>, size = N_MOVES): Prediction {
  if (policy.length !== size || wdl.length !== 3) throw new Error("unexpected model output size");
  if (!legal.size) throw new Error("no legal moves");
  if ([...legal.keys()].some((i) => !Number.isFinite(policy[i])) || ![...wdl].every(Number.isFinite)) {
    throw new Error("The model returned invalid move probabilities.");
  }
  let max = -Infinity;
  for (const i of legal.keys()) max = Math.max(max, policy[i]);
  let sum = 0;
  const moves: MoveProb[] = [];
  for (const [i, move] of legal) {
    const e = Math.exp(policy[i] - max);
    sum += e;
    moves.push({ move, p: e });
  }
  for (const m of moves) m.p /= sum;
  moves.sort((a, b) => b.p - a.p);
  const vm = Math.max(wdl[0], wdl[1], wdl[2]);
  const ev = [Math.exp(wdl[0] - vm), Math.exp(wdl[1] - vm), Math.exp(wdl[2] - vm)];
  const vs = ev[0] + ev[1] + ev[2];
  return { moves, wdl: [ev[0] / vs, ev[1] / vs, ev[2] / vs] };
}

/**
 * Picks a move the way a human might: sample from the predicted
 * distribution after temperature and top-k. Temperature 0 plays the most
 * likely move; around 1 keeps the player's natural variety.
 */
export function sample(moves: MoveProb[], temperature: number, topK: number, rand = Math.random): MoveProb {
  if (moves.length === 0) throw new Error("no legal moves");
  if (!Number.isFinite(temperature) || temperature < 0 || !moves.every((m) => Number.isFinite(m.p) && m.p >= 0)
    || !moves.some((m) => m.p > 0)) throw new Error("invalid sampling distribution");
  if (temperature <= 0) return moves[0];
  const pool = moves.slice(0, Math.max(1, topK));
  const max = Math.max(...pool.map((m) => Math.log(m.p)));
  const w = pool.map((m) => Math.exp((Math.log(m.p) - max) / temperature));
  const total = w.reduce((a, b) => a + b, 0);
  let r = rand() * total;
  for (let i = 0; i < pool.length; i++) {
    r -= w[i];
    if (r < 0) return pool[i];
  }
  return pool[pool.length - 1];
}
