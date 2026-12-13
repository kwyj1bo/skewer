import { Chess } from "chess.js";
import { describe, expect, it, vi } from "vitest";
import { choosePracticeMove } from "../bot/practice-policy";
import type { EngineLine } from "../types";

const beforeStalemate = "8/2p3k1/p1q5/1P2K1p1/p5q1/8/8/8 b - - 0 50";
const engineLine = (move: string, cp: number, mate?: number): EngineLine => ({ move, san: "", cp, mate, pv: [move], pvSan: [], depth: 18 });
const analysis = (lines: EngineLine[]) => vi.fn(async () => ({ lines }));

describe("opponent practice selection", () => {
  it("does not turn the screenshot's winning position into stalemate", async () => {
    const game = new Chess(beforeStalemate);
    const stalemate = new Chess(game.fen());
    stalemate.move("axb5");
    expect(stalemate.isStalemate()).toBe(true);
    const analyse = analysis([engineLine("g4g3", -1800)]);
    const pick = await choosePracticeMove(game, [{ uci: "a6b5", p: 0.99 }], { analyse, rand: () => 0 });
    expect(pick.uci).not.toBe("a6b5");
    game.move(pick.uci);
    expect(game.isStalemate()).toBe(false);
    expect(game.isCheckmate()).toBe(true);
    expect(pick.source).toBe("rules");
  });

  it("rejects avoidable stalemate even when there is no mate in one", async () => {
    const game = new Chess("8/8/6K1/8/3Q4/8/8/7k w - - 0 1");
    const analyse = analysis([engineLine("g6g7", 1000)]);
    const pick = await choosePracticeMove(game, [{ uci: "d4f2", p: 1 }], { analyse });
    expect(pick.uci).toBe("g6g7");
    expect(pick.source).toBe("engine");
    expect(analyse).toHaveBeenCalledTimes(1);
  });

  it("does not repeat into a draw when a winning alternative was verified", async () => {
    const game = new Chess();
    for (const move of ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1"]) game.move(move);
    const repetition = new Chess();
    repetition.loadPgn(game.pgn());
    repetition.move("Ng8");
    expect(repetition.isThreefoldRepetition()).toBe(true);
    const analyse = analysis([engineLine("e7e5", -300)]);
    const pick = await choosePracticeMove(game, [{ uci: "f6g8", p: 1 }], { analyse });
    expect(pick.uci).toBe("e7e5");
    expect(analyse).toHaveBeenCalledTimes(1);
  });

  it("takes a mate in one even when the neural model overlooked it", async () => {
    const game = new Chess("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4");
    const analyse = analysis([]);
    const pick = await choosePracticeMove(game, [{ uci: "h5g5", p: 1 }], { analyse });
    game.move(pick.uci);
    expect(game.isCheckmate()).toBe(true);
    expect(analyse).not.toHaveBeenCalled();
  });

  it("rejects a losing model preference and keeps a sound personal alternative", async () => {
    const analyse = vi.fn(async (_fen: string, _count: number, _ms: number, _signal?: AbortSignal, searchMoves?: string[]) => ({
      lines: searchMoves ? [engineLine("e2e4", 35), engineLine("f2f3", -700)] : [engineLine("d2d4", 40)],
    }));
    const pick = await choosePracticeMove(new Chess(), [{ uci: "f2f3", p: 0.8 }, { uci: "e2e4", p: 0.2 }], { analyse, rand: () => 0 });
    expect(pick.uci).toBe("e2e4");
    expect(pick.source).toBe("model");
    expect(pick.corrected).toBe(true);
    expect(analyse).toHaveBeenCalledTimes(2);
  });

  it("uses the model's variety between sound alternatives", async () => {
    const analyse = analysis([engineLine("e2e4", 30), engineLine("d2d4", 28)]);
    const prefs = [{ uci: "e2e4", p: 0.75 }, { uci: "d2d4", p: 0.25 }];
    const pick = await choosePracticeMove(new Chess(), prefs, { analyse, rand: () => 0.99 });
    expect(pick.uci).toBe("d2d4");
  });

  it("does not play raw unverified moves when engine analysis is unavailable", async () => {
    await expect(choosePracticeMove(new Chess(), [{ uci: "f2f3", p: 1 }], {
      analyse: vi.fn(async () => { throw new Error("busy"); }),
    })).rejects.toThrow(/busy/);
  });

  it("does not continue searching after cancellation", async () => {
    const ctl = new AbortController();
    const analyse = vi.fn(async () => { ctl.abort(); return { lines: [engineLine("e2e4", 30)] }; });
    await expect(choosePracticeMove(new Chess(), [{ uci: "d2d4", p: 1 }], { analyse, signal: ctl.signal })).rejects.toThrow();
    expect(analyse).toHaveBeenCalledTimes(1);
  });
});

it("does not throw away a forced mate for a high-probability non-mating line", async () => {
  const analyse = vi.fn(async (_fen: string, _count: number, _ms: number, _signal?: AbortSignal, restricted?: string[]) => ({
    lines: restricted ? [engineLine("e2e4", 900)] : [engineLine("d2d4", 0, 6)],
  }));
  const move = await choosePracticeMove(new Chess(), [{ uci: "e2e4", p: 1 }], { analyse });
  expect(move.uci).toBe("d2d4");
  expect(move.source).toBe("engine");
});

it("does not prolong a verified mate to follow the model's preference", async () => {
  const analyse = vi.fn(async (_fen: string, _count: number, _ms: number, _signal?: AbortSignal, restricted?: string[]) => ({
    lines: restricted ? [engineLine("e2e4", 0, 8)] : [engineLine("d2d4", 0, 6)],
  }));
  const move = await choosePracticeMove(new Chess(), [{ uci: "e2e4", p: 1 }], { analyse });
  expect(move.uci).toBe("d2d4");
  expect(move.source).toBe("engine");
});

it("handles black's centipawn perspective correctly", async () => {
  const game = new Chess(); game.move("e4");
  const analyse = vi.fn(async (_fen: string, _count: number, _ms: number, _signal?: AbortSignal, restricted?: string[]) => ({
    lines: restricted ? [engineLine("e7e5", -20), engineLine("f7f6", 500)] : [engineLine("c7c5", -25)],
  }));
  const move = await choosePracticeMove(game, [{ uci: "f7f6", p: 0.99 }, { uci: "e7e5", p: 0.01 }], { analyse });
  expect(move.uci).toBe("e7e5");
});

it("keeps drawing chances when the model is losing", async () => {
  const game = new Chess("8/8/6K1/8/3Q4/8/8/7k w - - 0 1");
  const analyse = analysis([engineLine("g6g7", -900)]);
  // In a synthetic losing evaluation, an actual draw beats the engine's losing continuation.
  const pick = await choosePracticeMove(game, [{ uci: "d4f2", p: 1 }], { analyse: vi.fn(async (_fen, _n, _ms, _signal, restricted) => ({
    lines: restricted ? [engineLine("d4f2", 12345)] : await analyse().then((r) => r.lines),
  })) });
  expect(pick.uci).toBe("d4f2");
});
