import { Chess } from "chess.js";
import { describe, expect, it } from "vitest";
import { phaseOf, pickHumanMove, type Candidate } from "../bot/guard";

const cands: Candidate[] = [
  { uci: "e2e4", san: "e4", p: 0.5, loss: 0.01 },
  { uci: "d1h5", san: "Qh5", p: 0.3, loss: 0.35 },
  { uci: "g2g4", san: "g4", p: 0.2, loss: 0.25 },
];

describe("pickHumanMove", () => {
  it("uses the report threshold after converting winning chances to score share", () => {
    // Backend chances span -1..1; a .2 drop is a .1 drop in 0..1 score share.
    const move: Candidate = { uci: "e2e4", san: "e4", p: 1, loss: 0.12 };
    expect(pickHumanMove([move], 1, 1, () => 0).kind).toBe("mistake");
    expect(pickHumanMove([{ ...move, loss: 0.099 }], 1, 1, () => 0).kind).toBe("sound");
  });
  it("errs at the player's rate and otherwise plays a sound move", () => {
    let seed = 1;
    const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    let errors = 0;
    const n = 20000;
    for (let i = 0; i < n; i++) if (pickHumanMove(cands, 0.12, 1, rand).kind === "mistake") errors++;
    expect(errors / n).toBeGreaterThan(0.11);
    expect(errors / n).toBeLessThan(0.13);
  });

  it("never errs with a zero rate, and falls back to the engine when nothing is sound", () => {
    expect(pickHumanMove(cands, 0, 1).move?.san).toBe("e4");
    expect(pickHumanMove(cands.slice(1), 0, 1).kind).toBe("engine");
  });
});

describe("phaseOf", () => {
  it("matches the backend rule", () => {
    expect(phaseOf(new Chess())).toBe("opening");
    expect(phaseOf(new Chess("8/5k2/8/8/8/8/3R4/4K3 w - - 0 60"))).toBe("endgame");
    expect(phaseOf(new Chess("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 15"))).toBe("middlegame");
  });
});
