// Opening-tree helpers for the Openings lab and the Battle plan. The tree comes
// from the report (apps/api/internal/report/tree.go): counts are games, and
// W/D/L are from the scouted player's side.
import type { TreeNode } from "./types";
import { score, wilson } from "./stats";

export type Path = TreeNode[]; // from the root's child down to the current node

/** "1.e4 c5 2.Nf3" for a list of SAN moves starting from the initial position. */
export function movesText(sans: string[], startPly = 0): string {
  return sans.map((s, i) => {
    const ply = startPly + i;
    if (ply % 2 === 0) return `${ply / 2 + 1}.${s}`;
    return i === 0 ? `${Math.floor(ply / 2) + 1}...${s}` : s;
  }).join(" ");
}

/** Follows a list of UCI moves from the root; stops where the tree ends. */
export function walk(root: TreeNode, ucis: string[]): Path {
  const path: Path = [];
  let node = root;
  for (const u of ucis) {
    const next = node.c?.find((c) => c.uci === u);
    if (!next) break;
    path.push(next);
    node = next;
  }
  return path;
}

export type LineToPrepare = {
  path: Path; games: number; reach: number; score: number; low: number; high: number;
  /** What their score is compared with: the Elo expectation in that line, or their usual score with that colour. */
  baseline: number; basis: "ratings" | "average"; value: number;
};

/**
 * What a line's score should be compared with. When most games in it have
 * both ratings, it is the score the ratings predict there: a line where they
 * only met stronger players is not a weakness. Otherwise their usual score.
 */
export function lineBaseline(node: TreeNode, average: number): { baseline: number; basis: "ratings" | "average" } {
  if (ratedSample(node)) return { baseline: node.e! / node.r!, basis: "ratings" };
  return { baseline: average, basis: "average" };
}

/** True when the line's rated games are a usable sample (80%+ of its games, with points recorded). */
function ratedSample(node: TreeNode): boolean {
  return !!node.r && node.e !== undefined && node.rp !== undefined && node.r >= 0.8 * node.n;
}

/**
 * The games a line is judged on, as points and count. With a rating baseline
 * these are the rated games only, the same population the expectation
 * covers; otherwise all games.
 */
function sample(node: TreeNode): { points: number; n: number } {
  if (ratedSample(node)) return { points: node.rp!, n: node.r! };
  return { points: node.w + node.d / 2, n: node.n };
}

/**
 * Lines worth preparing: positions they reach in at least minGames games and
 * score worse in than expected (see lineBaseline). Value = how often they get
 * there x the shortfall, with the score shrunk towards the baseline by k
 * pseudo-games, so two losses do not outrank twenty games. Shortfalls under
 * minGap (after shrinking) are noise and left out. A line is skipped if one
 * already chosen contains it or is contained by it.
 */
export function linesToPrepare(root: TreeNode, { minGames = 4, k = 6, limit = 5, minGap = 0.05 } = {}): LineToPrepare[] {
  const average = score(root.w, root.d, root.l) ?? 0.5;
  const all: LineToPrepare[] = [];
  const visit = (node: TreeNode, path: Path) => {
    for (const c of node.c ?? []) {
      const p = [...path, c];
      if (c.n >= minGames && p.length >= 2) {
        const { baseline, basis } = lineBaseline(c, average);
        const { points, n } = sample(c);
        const s = points / n;
        const shrunk = (points + k * baseline) / (n + k);
        const [low, high] = wilson(s, n);
        const gap = baseline - shrunk;
        if (gap >= minGap) all.push({ path: p, games: n, reach: c.n / root.n, score: s, low, high, baseline, basis, value: (c.n / root.n) * gap });
      }
      visit(c, p);
    }
  };
  visit(root, []);
  all.sort((a, b) => b.value - a.value);
  const chosen: LineToPrepare[] = [];
  const prefix = (a: Path, b: Path) => a.length <= b.length && a.every((n, i) => n === b[i]);
  for (const l of all) {
    if (chosen.some((c) => prefix(c.path, l.path) || prefix(l.path, c.path))) continue;
    chosen.push(l);
    if (chosen.length === limit) break;
  }
  return chosen;
}

/** Their main line: follow the most played move while it has enough games. */
export function mainLine(root: TreeNode, minGames = 3): Path {
  const path: Path = [];
  let node = root;
  for (;;) {
    const top = (node.c ?? []).reduce<TreeNode | null>((best, c) => (!best || c.n > best.n ? c : best), null);
    if (!top || top.n < minGames) break;
    node = top;
    path.push(node);
  }
  return path;
}

/** The mirror of linesToPrepare: positions where they score better than usual. */
export function strongLines(root: TreeNode, { minGames = 4, k = 6, limit = 3 } = {}): LineToPrepare[] {
  // Their opponents' view: wins and losses swap, and so do expected scores.
  const flipped = (n: TreeNode): TreeNode => ({
    ...n, w: n.l, l: n.w,
    e: n.r !== undefined && n.e !== undefined ? n.r - n.e : undefined,
    rp: n.r !== undefined && n.rp !== undefined ? n.r - n.rp : undefined,
    c: n.c?.map(flipped),
  });
  return linesToPrepare(flipped(root), { minGames, k, limit }).map((l) => {
    const orig = walk(root, l.path.map((p) => p.uci!));
    const last = orig[orig.length - 1];
    const { points, n } = sample(last);
    const s = points / n;
    const [low, high] = wilson(s, n);
    return { ...l, path: orig, score: s, low, high, baseline: 1 - l.baseline };
  });
}

export type MeetingLine = { path: Path; mine: TreeNode; theirs: TreeNode; weight: number };

/**
 * Where two repertoires meet: the deepest positions that appear in both your
 * tree (your games with one colour) and theirs (their games with the other
 * colour), matched move by move from the start. Ranked by the smaller of the
 * two shares, so a line counts only if both of you actually go there.
 * Transpositions are not matched (the trees are move sequences).
 */
export function meetingLines(mine: TreeNode, theirs: TreeNode, limit = 5): MeetingLine[] {
  const out: MeetingLine[] = [];
  const visit = (a: TreeNode, b: TreeNode, path: Path) => {
    const common = (a.c ?? []).flatMap((ca) => {
      const cb = b.c?.find((x) => x.uci === ca.uci);
      return cb ? [[ca, cb] as const] : [];
    });
    if (common.length === 0) {
      if (path.length >= 2) out.push({ path, mine: a, theirs: b, weight: Math.min(a.n / mine.n, b.n / theirs.n) });
      return;
    }
    for (const [ca, cb] of common) visit(ca, cb, [...path, cb]);
  };
  visit(mine, theirs, []);
  return out.sort((x, y) => y.weight - x.weight || y.path.length - x.path.length).slice(0, limit);
}
