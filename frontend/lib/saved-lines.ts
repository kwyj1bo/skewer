// Lines a user saves while preparing, per opponent, in this browser only.
import { movesText } from "./tree";

export type SavedLine = { id: string; theirs: "white" | "black"; ucis: string[]; sans: string[]; note: string; at: string };

const key = (playerId: number) => `skewer:lines:${playerId}`;

export function readLines(playerId: number): SavedLine[] {
  try {
    const v = JSON.parse(localStorage.getItem(key(playerId)) ?? "[]");
    return Array.isArray(v) ? v.filter((x) => x && Array.isArray(x.ucis) && Array.isArray(x.sans)) : [];
  } catch {
    return [];
  }
}

export function writeLines(playerId: number, lines: SavedLine[]) {
  try {
    localStorage.setItem(key(playerId), JSON.stringify(lines));
  } catch { /* storage unavailable */ }
}

/** Saved lines as PGN from the initial position, the note as a comment. */
export function linesToPGN(lines: SavedLine[], opponent: string): string {
  return lines.map((l) => [
    `[Event "Skewer prep: ${opponent} has ${l.theirs}"]`,
    `[Result "*"]`,
    "",
    `${l.note ? `{${l.note.replace(/[{}]/g, "")}} ` : ""}${movesText(l.sans).replace(/(\d+)\./g, "$1. ")} *`,
    "",
  ].join("\n")).join("\n");
}
