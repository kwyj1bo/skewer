import { Chess } from "chess.js";
import { describe, expect, it } from "vitest";
import { legalMoves, N_MOVES } from "../bot/encoding";
import { fromLogits, sample } from "../bot/model";

describe("bot output handling", () => {
  it("normalises over legal moves only", () => {
    const g = new Chess();
    const legal = legalMoves(g);
    const policy = new Float32Array(N_MOVES).fill(50); // illegal moves get huge logits: they must be ignored
    const e4 = [...legal.entries()].find(([, m]) => m.san === "e4")![0];
    for (const i of legal.keys()) policy[i] = 0;
    policy[e4] = 3;
    const pred = fromLogits(policy, new Float32Array([0, 0, Math.log(2)]), legal);
    expect(pred.moves).toHaveLength(20);
    expect(pred.moves[0].move.san).toBe("e4");
    expect(pred.moves.reduce((s, m) => s + m.p, 0)).toBeCloseTo(1);
    expect(pred.wdl[2]).toBeCloseTo(0.5);
  });

  it("samples with temperature and top-k", () => {
    const moves = [{ p: 0.6 }, { p: 0.3 }, { p: 0.1 }].map((x, i) => ({ ...x, move: { san: String(i) } as never }));
    expect(sample(moves, 0, 3, () => 0.99).p).toBe(0.6);
    expect(sample(moves, 1, 1, () => 0.99).p).toBe(0.6);
    expect(sample(moves, 1, 3, () => 0.95).p).toBe(0.1);
    expect(sample(moves, 1, 3, () => 0.5).p).toBe(0.6);
  });
});
