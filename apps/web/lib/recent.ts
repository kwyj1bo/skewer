// Recently opened reports, kept in this browser only. A shared list on the
// server would show everyone who is being scouted by whom.
export type RecentScout = {
  id: string;
  username: string;
  platform: string;
  timeClass: string;
  games: number;
  at: string;
};

const KEY = "skewer:recent";
const MAX = 50;

export function readRecent(): RecentScout[] {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(v) ? v.filter(validRecent).slice(0, MAX) : [];
  } catch {
    return [];
  }
}

export function rememberScout(s: RecentScout) {
  try {
    const rest = readRecent().filter(
      (x) => x.id !== s.id && !(x.username === s.username && x.platform === s.platform && x.timeClass === s.timeClass),
    );
    localStorage.setItem(KEY, JSON.stringify([s, ...rest].slice(0, MAX)));
  } catch {
    /* storage unavailable: nothing to remember */
  }
}

function validRecent(value: unknown): value is RecentScout {
  if (!value || typeof value !== "object") return false;
  const s = value as Record<string, unknown>;
  return (
    typeof s.id === "string" &&
    typeof s.username === "string" &&
    typeof s.platform === "string" && ["lichess", "chesscom", "upload"].includes(s.platform) &&
    typeof s.timeClass === "string" &&
    typeof s.games === "number" &&
    Number.isFinite(s.games) &&
    s.games >= 0 &&
    typeof s.at === "string"
  );
}
