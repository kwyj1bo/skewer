// Runs Skewer's move-prediction networks in the browser with onnxruntime-web.
// A model gives, for a position, the probability that a player of a given
// rating (or one specific player, for personal models) picks each legal
// move, plus the chances that they win, draw or lose from here.
import type { Chess, Move } from "chess.js";
import { encodePlanes, legalMoves, N_MOVES, N_PLANES } from "./encoding";

type Ort = typeof import("onnxruntime-web/wasm");
type Session = import("onnxruntime-web/wasm").InferenceSession;

let ortPromise: Promise<Ort> | null = null;
const sessions = new Map<string, Promise<Session>>();

async function runtime(): Promise<Ort> {
  ortPromise ??= import("onnxruntime-web/wasm").then((ort) => {
    ort.env.wasm.wasmPaths = "/ort/";
    ort.env.wasm.numThreads = 1; // no cross-origin isolation needed; the model is small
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
  }
  return s;
}

export type MoveProb = { move: Move; p: number };
export type Prediction = { moves: MoveProb[]; wdl: [number, number, number] }; // mover's view: loss, draw, win

export async function predict(url: string, game: Chess): Promise<Prediction> {
  const [ort, session] = await Promise.all([runtime(), loadModel(url)]);
  const input = new ort.Tensor("float32", encodePlanes(game), [1, N_PLANES, 8, 8]);
  const out = await session.run({ planes: input });
  return fromLogits(out.policy.data as Float32Array, out.wdl.data as Float32Array, legalMoves(game));
}

/** Softmax over legal moves only; exported for tests. */
export function fromLogits(policy: Float32Array, wdl: Float32Array, legal: Map<number, Move>): Prediction {
  if (policy.length !== N_MOVES) throw new Error("unexpected policy size");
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
  if (temperature <= 0) return moves[0];
  const pool = moves.slice(0, Math.max(1, topK));
  const w = pool.map((m) => Math.pow(m.p, 1 / temperature));
  const total = w.reduce((a, b) => a + b, 0);
  let r = rand() * total;
  for (let i = 0; i < pool.length; i++) {
    r -= w[i];
    if (r < 0) return pool[i];
  }
  return pool[pool.length - 1];
}
