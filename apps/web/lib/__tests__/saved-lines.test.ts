import { describe, expect, it } from "vitest";
import { linesToPGN } from "../saved-lines";

describe("linesToPGN", () => {
  it("writes numbered moves and the note", () => {
    const pgn = linesToPGN([{ id: "a", theirs: "black", ucis: ["e2e4", "c7c5", "g1f3"], sans: ["e4", "c5", "Nf3"], note: "main {test}", at: "" }], "Opp");
    expect(pgn).toContain('[Event "Skewer prep: Opp has black"]');
    expect(pgn).toContain("{main test} 1. e4 c5 2. Nf3 *");
  });
});

describe("PGN escaping", () => {
  it("escapes tags and strips braces from comments", () => {
    const pgn = linesToPGN([{ id: "b", theirs: "white", ucis: ["e2e4"], sans: ["e4"], note: "a}b{c", at: "" }], 'Bad "name" \\ }');
    expect(pgn).toContain('[Event "Skewer prep: Bad \\"name\\" \\\\ } has white"]');
    expect(pgn).toContain("{abc} 1. e4 *");
  });
});
