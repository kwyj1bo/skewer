import { describe, expect, it } from "vitest";
import { linesToPrepare, mainLine, movesText, walk } from "../tree";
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
