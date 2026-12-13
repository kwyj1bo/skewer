import { describe, expect, it } from "vitest";
import { judgeBySearch, judgeKnown, puzzlesToPGN, winningChances } from "../puzzle";
import type { Puzzle, PuzzleMove } from "../types";

const mv = (uci: string, san: string, chances: number): PuzzleMove =>
  ({ uci, san, cp: 0, chances, lineSan: [san], lineUci: [uci], capture: false, check: false });

const puzzle = (solverColor: "white" | "black"): Puzzle => ({
  id: "1-2", gameId: 1, ply: 2, gameUrl: "", opening: "", phase: "middlegame", fenBefore: "", fen: "",
  solverColor, theirMove: "Nf6", theirUci: "g8f6", moveNumber: "3...", judgement: "blunder", winDrop: 0.6,
  solutions: [mv("h5f7", "Qxf7#", 0.95), mv("e7e8q", "e8=Q", 0.9)], others: [mv("d2d3", "d3", 0.05)],
  unique: false, difficulty: "easy",
});

describe("puzzle judging", () => {
  it("accepts every listed solution, promotions included", () => {
    expect(judgeKnown(puzzle("white"), "h5f7")).toMatchObject({ kind: "solution", san: "Qxf7#", also: ["e8=Q"] });
    expect(judgeKnown(puzzle("white"), "e7e8")).toMatchObject({ kind: "solution", san: "e8=Q" });
  });

  it("rejects a listed weaker line and asks the engine about the rest", () => {
    expect(judgeKnown(puzzle("white"), "d2d3")).toMatchObject({ kind: "miss" });
    expect(judgeKnown(puzzle("white"), "a2a3")).toEqual({ kind: "unknown" });
  });

  it("judges a searched move from the solver's side", () => {
    // +900 for White is nearly as good as the best for a White solver...
    expect(judgeBySearch(puzzle("white"), "Qh4", 900).kind).toBe("solution");
    // ...and terrible for a Black solver.
    expect(judgeBySearch(puzzle("black"), "Qh4", 900).kind).toBe("miss");
    expect(judgeBySearch(puzzle("white"), "a3", 50).kind).toBe("miss");
  });

  it("clamps mate scores like the backend", () => {
    expect(winningChances(0, 3)).toBeCloseTo(winningChances(1000));
    expect(winningChances(0, -2)).toBeCloseTo(-winningChances(1000));
  });
});

describe("puzzlesToPGN", () => {
  it("writes a FEN start and numbers moves for a Black solver", () => {
    const p = { ...puzzle("black"), ply: 40, fen: "6k1/5ppp/8/8/8/8/5PPP/3R2K1 b - -",
      solutions: [{ ...mv("g8f8", "Kf8", 0.5), lineSan: ["Kf8", "Rd8#"] }] };
    const pgn = puzzlesToPGN([p], "Opp");
    expect(pgn).toContain('[FEN "6k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 21"]');
    expect(pgn).toContain("21... Kf8 22. Rd8# *");
  });
});
