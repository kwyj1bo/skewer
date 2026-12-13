import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { Chess } from "chess.js";
import { describe, expect, it } from "vitest";
import { encodePlanes, legalMoves } from "../bot/encoding";

type Fixture = { positions: { fen: string; ones: number[]; legal: number[]; moves: Record<string, number> }[] };
const fixture: Fixture = JSON.parse(readFileSync(resolve(__dirname, "../../../../services/ml/tests/fixtures/encoding.json"), "utf8"));

describe("bot encoding matches the Python training code", () => {
  for (const p of fixture.positions) {
    it(p.fen, () => {
      const g = new Chess(p.fen);
      const planes = encodePlanes(g);
      const ones = [...planes.keys()].filter((i) => planes[i] === 1);
      expect(ones).toEqual(p.ones);
      const legal = legalMoves(g);
      expect([...legal.keys()].sort((a, b) => a - b)).toEqual(p.legal);
      for (const [uci, idx] of Object.entries(p.moves)) {
        const m = legal.get(idx);
        expect(m && m.from + m.to + (m.promotion ?? "")).toBe(uci);
      }
    });
  }
});
