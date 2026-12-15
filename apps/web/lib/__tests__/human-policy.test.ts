import { Chess } from "chess.js";
import { describe, expect, it, vi } from "vitest";
import { humanReply } from "../bot/human-policy";
import { fromLogits, type Prediction } from "../bot/model";
import { legalMoves, N_MOVES } from "../bot/encoding";

describe("pure human policy", () => {
  it("keeps a predicted mistake and has no dependency on engine availability", async () => {
    const game = new Chess();
    const moves = game.moves({ verbose: true });
    const prediction: Prediction = { moves: [
      { move: moves.find((m) => m.lan === "f2f3")!, p: 0.9 },
      { move: moves.find((m) => m.lan === "e2e4")!, p: 0.1 },
    ], wdl: [0.3, 0.4, 0.3] };
    const predict = vi.fn(async () => prediction);
    const options = { predict, temperature: 1, rand: () => 0.5 };
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("Stockfish unavailable"); }));
    const unavailable = await humanReply("personal.onnx", game, options);
    vi.stubGlobal("fetch", vi.fn(async () => ({ lines: [{ move: "e2e4", cp: 1000 }] })));
    const available = await humanReply("personal.onnx", game, options);
    expect(available.move.lan).toBe("f2f3");
    expect(unavailable.move.lan).toBe(available.move.lan);
    expect(fetch).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("samples beyond the previous top-eight cutoff", async () => {
    const game = new Chess();
    const moves = game.moves({ verbose: true }).map((move) => ({ move, p: 0.05 }));
    const choice = await humanReply("personal.onnx", game, { temperature: 1, rand: () => 0.99,
      predict: async () => ({ moves, wdl: [0, 1, 0] }) });
    expect(choice.move.lan).toBe(moves[moves.length - 1].move.lan);
  });

  it("pauses on invalid model output instead of substituting an engine move", async () => {
    const game = new Chess();
    const move = game.moves({ verbose: true })[0];
    await expect(humanReply("personal.onnx", game, { temperature: 1,
      predict: async () => ({ moves: [{ move, p: NaN }], wdl: [0, 0, 0] }) })).rejects.toThrow(/invalid/);
  });

  it("rejects nonfinite legal logits at the model boundary", () => {
    const game = new Chess();
    const policy = new Float32Array(N_MOVES);
    policy[[...legalMoves(game).keys()][0]] = NaN;
    expect(() => fromLogits(policy, new Float32Array([0, 0, 0]), legalMoves(game))).toThrow(/invalid/);
  });
});
