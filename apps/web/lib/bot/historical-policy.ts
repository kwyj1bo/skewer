import { Chess } from "chess.js";
import type { MoveProb } from "./model";

export type HistoricalArtifact = {
  version: 1;
  alpha: number | null;
  history: {
    version: 1;
    gameIds: number[];
    counts: Record<string, Record<string, number>>;
    metadata: Record<string, unknown>;
  };
};

const artifacts = new Map<string, Promise<HistoricalArtifact>>();
const CACHE_SIZE = 2;

export async function loadHistoricalPolicy(url: string): Promise<HistoricalArtifact> {
  const cached = artifacts.get(url);
  if (cached) {
    artifacts.delete(url);
    artifacts.set(url, cached);
    return cached;
  }
  const pending = fetchArtifact(url);
  artifacts.set(url, pending);
  while (artifacts.size > CACHE_SIZE) artifacts.delete(artifacts.keys().next().value!);
  try {
    return await pending;
  } catch (error) {
    if (artifacts.get(url) === pending) artifacts.delete(url);
    throw error;
  }
}

export function clearHistoricalPolicyCache() {
  artifacts.clear();
}

export function historicalPositionKey(game: Chess): string {
  // chess.js omits an en passant square unless a legal capture exists, like python-chess EPD.
  return game.fen().split(" ").slice(0, 4).join(" ");
}

export function mixHistoricalPolicy(game: Chess, moves: MoveProb[], temperature: number,
  artifact: HistoricalArtifact): MoveProb[] {
  const neural = temperedPolicy(game, moves, temperature);
  const counts = artifact.history.counts[historicalPositionKey(game)];
  if (!counts || artifact.alpha === null) return neural;
  const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
  const alpha = artifact.alpha;
  return neural.map(({ move, p }) => ({ move, p: ((counts[move.lan] ?? 0) + alpha * p) / (total + alpha) }))
    .sort((a, b) => b.p - a.p);
}

export function validateHistoricalArtifact(value: unknown): HistoricalArtifact {
  if (!isRecord(value) || value.version !== 1
    || !(value.alpha === null || (typeof value.alpha === "number" && Number.isFinite(value.alpha) && value.alpha > 0))
    || !isRecord(value.history)) throw new Error("Invalid historical policy artifact.");
  const history = value.history;
  if (history.version !== 1 || !Array.isArray(history.gameIds)
    || !history.gameIds.every((id) => Number.isSafeInteger(id))
    || new Set(history.gameIds).size !== history.gameIds.length
    || !isRecord(history.counts) || !isRecord(history.metadata)) throw new Error("Invalid historical policy history.");
  for (const [key, counts] of Object.entries(history.counts)) {
    const board = new Chess(`${key} 0 1`);
    const legal = new Set(board.moves({ verbose: true }).map((move) => move.lan));
    if (historicalPositionKey(board) !== key || !isRecord(counts) || !Object.keys(counts).length)
      throw new Error("Invalid historical policy position.");
    let total = 0;
    for (const [move, count] of Object.entries(counts)) {
      if (!legal.has(move) || typeof count !== "number" || !Number.isFinite(count) || count <= 0)
        throw new Error("Invalid historical policy move count.");
      total += count;
    }
    if (!Number.isFinite(total)) throw new Error("Invalid historical policy count total.");
  }
  return value as HistoricalArtifact;
}

async function fetchArtifact(url: string): Promise<HistoricalArtifact> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not load opponent history (${response.status}).`);
  const value: unknown = await response.json();
  if (value === null) throw new Error("The expected opponent historical policy is missing.");
  return validateHistoricalArtifact(value);
}

function temperedPolicy(game: Chess, moves: MoveProb[], temperature: number): MoveProb[] {
  if (!Number.isFinite(temperature) || temperature < 0 || !moves.length
    || moves.some(({ p }) => !Number.isFinite(p) || p < 0)) throw new Error("Invalid neural policy probabilities.");
  const legal = game.moves({ verbose: true });
  const legalUci = new Set(legal.map((move) => move.lan));
  const values = new Map(moves.map(({ move, p }) => [move.lan, p]));
  if (values.size !== moves.length || moves.some(({ move }) => !legalUci.has(move.lan)))
    throw new Error("Invalid neural policy moves.");
  const maximum = Math.max(...moves.map(({ p }) => p));
  if (maximum <= 0) throw new Error("Neural policy has no probability mass.");
  const best = moves.reduce((first, next) => next.p > first.p ? next : first).move.lan;
  const weights = legal.map((move) => temperature === 0 ? Number(move.lan === best)
    : Math.exp((Math.log(values.get(move.lan) ?? 0) - Math.log(maximum)) / temperature));
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  return legal.map((move, index) => ({ move, p: weights[index] / total })).sort((a, b) => b.p - a.p);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
