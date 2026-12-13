"use client";

import type { LineToPrepare } from "@/lib/tree";
import { movesText } from "@/lib/tree";
import { Badge } from "@/components/ui/kit";
import { pct, plural } from "@/components/report/parts";

/**
 * Lines from linesToPrepare / strongLines, with the evidence: games, their
 * score with its 95% range, and what it is compared with. Used by Overview,
 * the Openings lab and the Battle plan, so all three say the same thing.
 */
export default function LineList({ lines, empty, onOpen, theirs }: {
  lines: LineToPrepare[]; empty: string; onOpen: (l: LineToPrepare) => void; theirs?: "white" | "black";
}) {
  if (lines.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ol className="flex flex-col gap-2 text-sm">
      {lines.map((l) => (
        <li key={l.path.map((p) => p.uci).join(" ")}>
          <button onClick={() => onOpen(l)} className="w-full rounded-lg bg-raised/60 px-3 py-2 text-left hover:bg-raised">
            <span className="font-semibold">{movesText(l.path.map((p) => p.san!))}</span>
            <span className="tabular mt-0.5 block text-xs text-soft">
              {plural(l.games, "game")}{theirs && ` (${pct(l.reach)} of their ${theirs} games)`} · they score {pct(l.score)}
              <span className="text-faint"> ({pct(l.low)}–{pct(l.high)})</span>
              {" "}vs {pct(l.baseline)} {l.basis === "ratings" ? "expected from the ratings" : "usually"}
              {l.games < 10 && <> · <Badge tone="warn">small sample</Badge></>}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}
