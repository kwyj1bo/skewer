import { describe, expect, it } from "vitest";
import { linesToPGN } from "../saved-lines";

describe("linesToPGN", () => {
  it("writes numbered moves and the note", () => {
    const pgn = linesToPGN([{ id: "a", theirs: "black", ucis: ["e2e4", "c7c5", "g1f3"], sans: ["e4", "c5", "Nf3"], note: "main {test}", at: "" }], "Opp");
    expect(pgn).toContain('[Event "Skewer prep: Opp has black"]');
    expect(pgn).toContain("{main test} 1. e4 c5 2. Nf3 *");
  });
});
