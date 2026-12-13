import { describe, expect, it } from "vitest";
import { linesToPrepare, mainLine, meetingLines, movesText, walk } from "../tree";
import { shrunkScore, wilson } from "../stats";
import type { TreeNode } from "../types";

const n = (san: string, uci: string, w: number, d: number, l: number, c?: TreeNode[]): TreeNode => ({ san, uci, n: w + d + l, w, d, l, c });

// They have White: 20 games, 14 wins. After 1.e4 c5 they do badly (1 win of 8);
// after 1.e4 e5 well. One loss in a rare line must not be picked.
const root: TreeNode = {
  n: 20, w: 14, d: 0, l: 6,
  c: [n("e4", "e2e4", 13, 0, 6, [
    n("c5", "c7c5", 1, 0, 7, [n("Nf3", "g1f3", 1, 0, 7)]),
    n("e5", "e7e5", 10, 0, 0),
    n("e6", "e7e6", 0, 0, 1),
  ])],
};

describe("tree helpers", () => {
  it("numbers moves", () => {
    expect(movesText(["e4", "c5", "Nf3"])).toBe("1.e4 c5 2.Nf3");
    expect(movesText(["c5", "Nf3"], 1)).toBe("1...c5 2.Nf3");
  });

  it("walks uci paths and stops at unknown moves", () => {
    expect(walk(root, ["e2e4", "c7c5", "a2a3"]).map((x) => x.san)).toEqual(["e4", "c5"]);
  });

  it("ranks lines by reach x shrunk shortfall and drops overlaps", () => {
    const lines = linesToPrepare(root);
    expect(lines.length).toBe(1);
    expect(lines[0].path.map((x) => x.san)).toEqual(["e4", "c5"]);
    expect(lines[0].games).toBe(8);
    expect(lines[0].score).toBeCloseTo(1 / 8);
  });

  it("follows the main line", () => {
    expect(mainLine(root).map((x) => x.san)).toEqual(["e4", "e5"]);
  });

  it("shrinks small samples towards the prior", () => {
    expect(shrunkScore(0, 0, 2, 0.7)).toBeGreaterThan(0.5);
    const [lo, hi] = wilson(0.5, 10);
    expect(lo).toBeCloseTo(0.237, 2);
    expect(hi).toBeCloseTo(0.763, 2);
  });
});

describe("noise floor", () => {
  it("ignores lines only slightly below their usual score", () => {
    // 9 of 10 overall; 8.5 of 10 in the line: after shrinking, under 5 points worse.
    const r: TreeNode = { n: 20, w: 18, d: 0, l: 2, c: [{ san: "e4", uci: "e2e4", n: 10, w: 9, d: 0, l: 1, c: [{ san: "e5", uci: "e7e5", n: 10, w: 8, d: 1, l: 1 }] }] };
    expect(linesToPrepare(r)).toEqual([]);
  });
});

describe("meetingLines", () => {
  it("finds the deepest shared lines and ranks by the smaller share", () => {
    const mine: TreeNode = { n: 10, w: 5, d: 0, l: 5, c: [
      { san: "e4", uci: "e2e4", n: 10, w: 5, d: 0, l: 5, c: [
        { san: "c5", uci: "c7c5", n: 6, w: 3, d: 0, l: 3, c: [{ san: "Nf3", uci: "g1f3", n: 6, w: 3, d: 0, l: 3 }] },
        { san: "e5", uci: "e7e5", n: 4, w: 2, d: 0, l: 2 },
      ] },
    ] };
    const theirs: TreeNode = { n: 20, w: 10, d: 0, l: 10, c: [
      { san: "e4", uci: "e2e4", n: 12, w: 6, d: 0, l: 6, c: [
        { san: "c5", uci: "c7c5", n: 12, w: 6, d: 0, l: 6, c: [{ san: "Nf3", uci: "g1f3", n: 5, w: 1, d: 0, l: 4 }, { san: "Nc3", uci: "b1c3", n: 7, w: 5, d: 0, l: 2 }] },
      ] },
      { san: "d4", uci: "d2d4", n: 8, w: 4, d: 0, l: 4 },
    ] };
    const lines = meetingLines(mine, theirs);
    expect(lines.map((l) => l.path.map((p) => p.san).join(" "))).toEqual(["e4 c5 Nf3"]);
    expect(lines[0].mine.n).toBe(6);
    expect(lines[0].theirs.n).toBe(5);
    expect(lines[0].weight).toBeCloseTo(0.25);
  });
});

describe("rating-expected baseline", () => {
  it("does not flag a line where they only met much stronger players", () => {
    // 2 wins of 8 in 1.e4 c5, but every opponent there was far stronger:
    // the ratings predicted about 15% (e = 1.2 over 8 rated games).
    const r: TreeNode = { n: 20, w: 14, d: 0, l: 6, e: 10, r: 20, rp: 14, c: [{ san: "e4", uci: "e2e4", n: 20, w: 14, d: 0, l: 6, e: 10, r: 20, rp: 14, c: [
      { san: "c5", uci: "c7c5", n: 8, w: 2, d: 0, l: 6, e: 1.2, r: 8, rp: 2 },
      { san: "e5", uci: "e7e5", n: 8, w: 2, d: 0, l: 6, e: 6, r: 8, rp: 2 },
    ] }] };
    const lines = linesToPrepare(r);
    // Only 1...e5 is a weakness: 25% where the ratings predicted 75%.
    expect(lines.map((l) => l.path.map((p) => p.san).join(" "))).toEqual(["e4 e5"]);
    expect(lines[0].basis).toBe("ratings");
    expect(lines[0].baseline).toBeCloseTo(0.75);
  });
});

describe("one population", () => {
  it("compares rated games with their own expectation, ignoring unrated losses", () => {
    // 10 games in the line: 8 rated with 6 points against 6 expected, plus 2
    // unrated losses. On the rated games they did exactly as expected.
    const line: TreeNode = { san: "e5", uci: "e7e5", n: 10, w: 6, d: 0, l: 4, e: 6, r: 8, rp: 6 };
    const r: TreeNode = { n: 10, w: 6, d: 0, l: 4, e: 6, r: 8, rp: 6, c: [{ san: "e4", uci: "e2e4", n: 10, w: 6, d: 0, l: 4, e: 6, r: 8, rp: 6, c: [line] }] };
    expect(linesToPrepare(r)).toEqual([]);
  });
});
