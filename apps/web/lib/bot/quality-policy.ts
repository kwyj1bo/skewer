/** Per-player engine weighting. The ML worker fits the same formula on held-out games. */
export function qualityProbabilities(candidates: { p: number; cp: number }[], temperature: number, penalty: number): number[] {
  const best = Math.max(...candidates.map((c) => Math.max(-1000, Math.min(1000, c.cp))));
  const logits = candidates.map((c) => {
    const loss = Math.min(1000, Math.max(0, best - Math.max(-1000, Math.min(1000, c.cp))));
    return Math.log(Math.max(1e-12, c.p)) / Math.max(0.1, Math.min(2, temperature)) - penalty * loss / 100;
  });
  const max = Math.max(...logits);
  const weights = logits.map((l) => Math.exp(l - max));
  const total = weights.reduce((a, b) => a + b, 0);
  return weights.map((w) => w / total);
}
