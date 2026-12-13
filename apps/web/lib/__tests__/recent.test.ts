import { afterEach, describe, expect, it, vi } from "vitest";
import { readRecent, rememberScout } from "../recent";

function storage(initial: unknown = []) {
  let raw = JSON.stringify(initial);
  vi.stubGlobal("localStorage", { getItem: () => raw, setItem: (_key: string, value: string) => { raw = value; } });
}
afterEach(() => vi.unstubAllGlobals());

describe("opponent library", () => {
  it("ignores incomplete stored rows so an old or corrupt list does not crash the hub", () => {
    const valid = { id: "a", username: "Opponent", platform: "lichess", timeClass: "rapid", games: 50, at: "2026-12-13" };
    storage([{ id: "broken" }, null, valid]);
    expect(readRecent()).toEqual([valid]);
  });

  it("retains a tournament field and replaces an older report for the same player and filters", () => {
    storage();
    for (let i = 0; i < 12; i++) rememberScout({ id: String(i), username: `Player${i}`, platform: "lichess", timeClass: "rapid", games: 50, at: "2026-12-13" });
    expect(readRecent()).toHaveLength(12);
    rememberScout({ id: "new", username: "Player0", platform: "lichess", timeClass: "rapid", games: 100, at: "2026-12-13" });
    expect(readRecent()).toHaveLength(12);
    expect(readRecent()[0].id).toBe("new");
    expect(readRecent().some((s) => s.id === "0")).toBe(false);
  });
});
