import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { Chess } from "chess.js";
import { describe, expect, it } from "vitest";
import { encodeMaiaHistory, maiaLegalMoves, MAIA_TOKEN_SIZE } from "../bot/maia-encoding";

type Case = { initialFen: string; moves: string[]; ones: number[]; legal: Record<string, number> };
const fixture: Case[] = JSON.parse(readFileSync(resolve(__dirname, "../../../../services/ml/tests/fixtures/maia-encoding.json"), "utf8"));

describe("Maia-3 encoding matches pinned upstream Python", () => {
  fixture.forEach((row, i) => it(`history and legal vocabulary ${i}`, () => {
    const game = new Chess(row.initialFen);
    for (const uci of row.moves) game.move(uci);
    const tokens = encodeMaiaHistory(game);
    expect(tokens.length).toBe(64 * MAIA_TOKEN_SIZE);
    expect([...tokens.keys()].filter((index) => tokens[index] === 1)).toEqual(row.ones);
    expect(Object.fromEntries([...maiaLegalMoves(game)].map(([index, move]) => [move.lan, index]))).toEqual(row.legal);
  }));
});
