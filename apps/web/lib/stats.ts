// Statistics helpers shared by the workspace. They mirror apps/api/internal/report.

/** 95% Wilson score interval for a proportion p over n trials. */
export function wilson(p: number, n: number): [number, number] {
  if (n === 0) return [0, 1];
  const z = 1.959964;
  const den = 1 + (z * z) / n;
  const centre = (p + (z * z) / (2 * n)) / den;
  const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / den;
  return [Math.max(0, centre - half), Math.min(1, centre + half)];
}

/** Score (wins + half draws) of a W/D/L record, or null with no games. */
export function score(w: number, d: number, l: number): number | null {
  const n = w + d + l;
  return n === 0 ? null : (w + d / 2) / n;
}

/**
 * How useful a line is to prepare against: how often they reach it times how
 * badly they score there, shrunk towards their overall score so that two
 * lucky results do not outrank twenty games. k is the pseudo-count (prior
 * strength) in games.
 */
export function shrunkScore(w: number, d: number, l: number, prior: number, k = 8): number {
  const n = w + d + l;
  return (w + d / 2 + k * prior) / (n + k);
}

/** "3 days ago", "5 months ago" from an ISO date. */
export function ago(iso: string | undefined, now = Date.now()): string {
  if (!iso) return "";
  const days = Math.floor((now - new Date(iso).getTime()) / 86_400_000);
  if (days < 1) return "today";
  if (days < 2) return "yesterday";
  if (days < 45) return `${days} days ago`;
  const months = Math.round(days / 30);
  if (months < 18) return `${months} months ago`;
  return `${Math.round(months / 12)} years ago`;
}
