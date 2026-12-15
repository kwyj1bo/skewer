import { Chess } from "chess.js";
import { afterEach, describe, expect, it, vi } from "vitest";
import { clearHistoricalPolicyCache, historicalPositionKey, loadHistoricalPolicy, mixHistoricalPolicy,
  validateHistoricalArtifact, type HistoricalArtifact } from "../bot/historical-policy";
import { humanPrediction, humanReply } from "../bot/human-policy";

function artifact(game = new Chess(), move = "e2e4", count = 9): HistoricalArtifact {
  return { version: 1, alpha: 1, history: { version: 1, gameIds: [1], metadata: {},
    counts: { [historicalPositionKey(game)]: { [move]: count } } } };
}

function uniform(game: Chess) {
  const moves = game.moves({ verbose: true });
  return moves.map((move) => ({ move, p: 1 / moves.length }));
}

afterEach(() => { clearHistoricalPolicyCache(); vi.unstubAllGlobals(); });

describe("historical human mixture", () => {
  it("uses Bayesian counts without hiding novel legal moves", () => {
    const game = new Chess();
    const moves = mixHistoricalPolicy(game, uniform(game), 1, artifact());
    expect(moves[0].move.lan).toBe("e2e4");
    expect(moves[0].p).toBeCloseTo(0.905);
    expect(moves).toHaveLength(20);
    expect(moves.reduce((sum, move) => sum + move.p, 0)).toBeCloseTo(1);
  });

  it("applies neural temperature before mixing", () => {
    const game = new Chess();
    const prior = uniform(game);
    prior.forEach((entry) => { entry.p = entry.move.lan === "d2d4" ? 0.81 : 0.01; });
    const mixed = mixHistoricalPolicy(game, prior, 0.5, artifact());
    expect(mixed.find(({ move }) => move.lan === "e2e4")!.p).toBeCloseTo((9 + 0.0001 / 0.658) / 10);
  });

  it("backs off on novel positions and explicit generic fallback", () => {
    const game = new Chess();
    const history = artifact();
    game.move("e4");
    expect(mixHistoricalPolicy(game, uniform(game), 1, history).map(({ p }) => p)).toEqual(uniform(game).map(({ p }) => p));
    expect(mixHistoricalPolicy(new Chess(), uniform(new Chess()), 1, { ...history, alpha: null })[0].p).toBeCloseTo(0.05);
  });

  it("shares transpositions, ignores clocks, and retains castling and legal en passant", () => {
    const first = new Chess(), second = new Chess();
    ["Nf3", "Nf6", "g3", "g6"].forEach((move) => first.move(move));
    ["g3", "g6", "Nf3", "Nf6"].forEach((move) => second.move(move));
    expect(historicalPositionKey(first)).toBe(historicalPositionKey(second));
    expect(historicalPositionKey(new Chess(first.fen().replace(/\d+ \d+$/, "20 30")))).toBe(historicalPositionKey(first));
    expect(historicalPositionKey(new Chess(first.fen().replace(" KQkq ", " - ")))).not.toBe(historicalPositionKey(first));
    expect(historicalPositionKey(new Chess("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"))).toContain(" d6");
    expect(historicalPositionKey(new Chess("k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"))).toMatch(/ -$/);
  });

  it("preserves black underpromotions and rejects illegal artifact moves", () => {
    const game = new Chess("4k3/8/8/8/8/8/p7/4K3 b - - 0 1");
    const history = validateHistoricalArtifact(artifact(game, "a2a1n"));
    expect(mixHistoricalPolicy(game, uniform(game), 1, history)[0].move.lan).toBe("a2a1n");
    expect(() => validateHistoricalArtifact(artifact(game, "e2e4"))).toThrow(/Invalid/);
  });

  it("rejects nonfinite counts, alpha and neural probabilities", () => {
    expect(() => validateHistoricalArtifact(artifact(new Chess(), "e2e4", Infinity))).toThrow(/Invalid/);
    expect(() => validateHistoricalArtifact({ ...artifact(), alpha: NaN })).toThrow(/Invalid/);
    const prior = uniform(new Chess());
    prior[0].p = NaN;
    expect(() => mixHistoricalPolicy(new Chess(), prior, 1, artifact())).toThrow(/Invalid/);
  });

  it("fetches once, bounds cache and retries failures explicitly", async () => {
    const fetcher = vi.fn(async () => ({ ok: true, json: async () => artifact() }));
    vi.stubGlobal("fetch", fetcher);
    await Promise.all([loadHistoricalPolicy("a"), loadHistoricalPolicy("a")]);
    expect(fetcher).toHaveBeenCalledTimes(1);
    await loadHistoricalPolicy("b");
    await loadHistoricalPolicy("c");
    await loadHistoricalPolicy("a");
    expect(fetcher).toHaveBeenCalledTimes(4);
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 503 })));
    await expect(loadHistoricalPolicy("missing")).rejects.toThrow(/503/);
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => null })));
    await expect(loadHistoricalPolicy("missing")).rejects.toThrow(/missing/);
  });

  it("uses history in humanReply and fails when an expected artifact is absent", async () => {
    const game = new Chess();
    const predict = async () => ({ moves: uniform(game), wdl: [0, 1, 0] as [number, number, number] });
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => artifact() })));
    const choice = await humanReply("model", game, { predict, temperature: 1, historyUrl: "history", rand: () => 0.5 });
    expect(choice.move.lan).toBe("e2e4");
    const displayed = await humanPrediction("model", game, { predict, temperature: 1, historyUrl: "history" });
    expect(displayed.moves[0].move.lan).toBe(choice.move.lan);
    expect(displayed.moves[0].p).toBeCloseTo(choice.probability);
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => null })));
    await expect(humanReply("model", game, { predict, temperature: 1, historyUrl: "absent" })).rejects.toThrow(/missing/);
  });
});
