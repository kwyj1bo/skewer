import { Chess } from "chess.js";
import { describe, expect, it } from "vitest";
import { formatEval, fullFen, playUci, sampleBook, sideToMove, whiteShare } from "../chess";

describe("chess helpers", () => {
  it("expands four-field FENs from the backend", () => {
    expect(fullFen("8/8/8/8/8/8/8/K6k w - -")).toBe("8/8/8/8/8/8/8/K6k w - - 0 1");
    const start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    expect(fullFen(start)).toBe(start);
    expect(() => new Chess(fullFen("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -"))).not.toThrow();
  });

  it("reads the side to move", () => {
    expect(sideToMove("8/8/8/8/8/8/8/K6k b - - 0 1")).toBe("black");
  });

  it("plays UCI moves and rejects illegal ones", () => {
    const g = new Chess();
    expect(playUci(g, "e2e4")?.san).toBe("e4");
    expect(playUci(g, "e2e4")).toBeNull();
    const promo = new Chess("8/P7/8/8/8/8/8/K6k w - - 0 1");
    expect(playUci(promo, "a7a8n")?.san).toBe("a8=N");
  });

  it("formats evals", () => {
    expect(formatEval(130)).toBe("+1.3");
    expect(formatEval(-45)).toBe("-0.5");
    expect(formatEval(0, -3)).toBe("#-3");
  });

  it("maps evals to a 0..1 bar like the backend formula", () => {
    expect(whiteShare(0)).toBeCloseTo(0.5);
    expect(whiteShare(5000)).toBeCloseTo(whiteShare(1000));
    expect(whiteShare(0, 2)).toBe(1);
    expect(whiteShare(0, -2)).toBe(0);
  });

  it("samples book moves in proportion to how often they were played", () => {
    const moves = [{ san: "e4", count: 3 }, { san: "d4", count: 1 }];
    expect(sampleBook(moves, () => 0)?.san).toBe("e4");
    expect(sampleBook(moves, () => 0.74)?.san).toBe("e4");
    expect(sampleBook(moves, () => 0.76)?.san).toBe("d4");
    expect(sampleBook([], () => 0.5)).toBeNull();
  });
});

describe("game history", () => {
  it("preserves repetition when reconstructing a practice game", async () => {
    const { replayGame } = await import("../chess");
    const start = new Chess().fen();
    const cycle = ["g1f3", "g8f6", "f3g1", "f6g8"];
    const game = replayGame(start, [...cycle, ...cycle]);
    expect(game.isThreefoldRepetition()).toBe(true);
    expect(new Chess(game.fen()).isThreefoldRepetition()).toBe(false);
  });
});
