"use client";

import type { Report, TreeNode } from "@/lib/types";
import { score, wilson } from "@/lib/stats";
import { linesToPrepare, mainLine, movesText, strongLines, type LineToPrepare } from "@/lib/tree";
import { Badge, Empty, Panel, Segmented, WDLBar } from "@/components/ui/kit";
import { pct, plural } from "@/components/report/parts";
import PrepPanel from "@/components/prep/prep-panel";
import MyRepertoire from "./my-repertoire";
import { useTab } from "./workspace";

type Colour = "white" | "black";

/**
 * A preparation sheet for one game: everything comes from the report's numbers
 * and tree, so it needs no language model. Each item says how many games it
 * rests on.
 */
export default function BattlePlan({ report: r, scoutId }: { report: Report; scoutId: string }) {
  const [, go, params] = useTab();
  const you: Colour = params.get("you") === "black" ? "black" : "white";
  const theirs: Colour = you === "white" ? "black" : "white";
  const name = r.player.username;
  const rec = theirs === "white" ? r.asWhite : r.asBlack;
  const root = r.tree?.[theirs];
  const setYou = (c: Colour) => go("plan", { you: c });
  const openLine = (l: { path: TreeNode[] }) => go("openings", { as: theirs, line: l.path.map((p) => p.uci!).join(" ") });

  const prep = root ? linesToPrepare(root, { limit: 4 }) : [];
  const strong = root ? strongLines(root, { limit: 3 }) : [];
  const main = root ? mainLine(root) : [];
  const puzzles = (r.deep?.puzzles ?? []).filter((p) => p.solverColor === you);
  const families = (theirs === "white" ? r.openingsAsWhite : r.openingsAsBlack).slice(0, 5);
  // Insights about the other colour ("when you have black") do not apply to this game.
  const habits = r.insights.filter((s) => !s.includes(`when you have ${theirs}`) && !s.includes(`you have ${theirs}, steer`));
  const conversionSaid = habits.some((s) => s.startsWith("Dangerous when worse") || s.startsWith("Struggles to convert"));

  return (
    <div className="flex flex-col gap-6 print:gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
        <Segmented label="Your colour" value={you} onChange={setYou}
          options={[{ value: "white", label: "I have White" }, { value: "black", label: "I have Black" }]} />
        <button onClick={() => window.print()} className="rounded-md border border-line px-3 py-1.5 text-sm font-semibold text-soft hover:text-fg">Print</button>
      </div>

      <Panel>
        <h2 className="font-[family-name:var(--font-display)] text-2xl font-extrabold">You have {you} against {name}</h2>
        <p className="mt-1 text-sm text-soft">
          {name} has played {plural(rec.games, "game")} with {theirs} in this report ({r.timeClass}) and scored {pct(rec.score)}
          <span className="text-faint"> (95% range {pct(rec.scoreLow)}–{pct(rec.scoreHigh)})</span>.
          {rec.games < 20 && <> <Badge tone="warn">few games</Badge> Treat everything below as hints, not certainties.</>}
        </p>
      </Panel>

      {rec.games === 0 ? <Empty>No games with {theirs} in this report, so there is nothing to plan from.</Empty> : (
        <>
          <div className="grid gap-6 md:grid-cols-2">
            <Panel title="1. What to expect" hint={`Their most played moves with ${theirs}, from the opening tree.`}>
              {!root ? <p className="text-sm text-muted">Scout again to get the opening tree.</p> : (
                <div className="flex flex-col gap-3 text-sm">
                  {main.length > 0 && (
                    <button onClick={() => openLine({ path: main })} className="rounded-lg bg-raised/60 px-3 py-2 text-left hover:bg-raised">
                      <span className="text-xs text-muted">Main line</span>
                      <span className="block font-semibold">{movesText(main.map((n) => n.san!))}</span>
                      <span className="text-xs text-soft">{plural(main[main.length - 1].n, "game")}</span>
                    </button>
                  )}
                  <ExpectList root={root} theirs={theirs} onOpen={(path) => openLine({ path })} />
                </div>
              )}
            </Panel>
            <Panel title="2. Opening families" hint="By position, so transpositions count once.">
              <ul className="flex flex-col gap-2 text-sm">
                {families.map((f) => (
                  <li key={f.family} className="flex items-center gap-3">
                    <span className="min-w-0 flex-1 truncate">{f.family}</span>
                    <span className="tabular w-16 text-right text-xs text-muted">{plural(f.record.games, "game")}</span>
                    <WDLBar className="w-24" w={f.record.wins} d={f.record.draws} l={f.record.losses} />
                    <span className="tabular w-10 text-right">{pct(f.record.score)}</span>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>

          <div className="grid gap-6 md:grid-cols-2">
            <Panel title="3. Aim for" hint="Positions they reach often and score worse in than usual (small samples pulled towards their average).">
              <LineList lines={prep} empty="No line with 4+ games where they do worse than usual." onOpen={openLine} />
            </Panel>
            <Panel title="4. Be careful in" hint="Positions where they score better than usual.">
              <LineList lines={strong} empty="No line with 4+ games where they do better than usual." onOpen={openLine} />
            </Panel>
          </div>

          <div className="print:hidden"><MyRepertoire report={r} you={you} onOpen={(path) => openLine({ path })} /></div>

          <Panel title="5. Their habits" hint="Findings that pass the report's sample-size checks, with the numbers behind them.">
            <ul className="flex flex-col gap-2 text-sm">
              {habits.map((s) => <li key={s} className="flex gap-3"><span aria-hidden className="text-mint">▸</span>{s}</li>)}
              {habits.length === 0 && <li className="text-muted">No habit passes the checks with this many games.</li>}
              {r.conversion.winningGames >= 5 && !conversionSaid && (
                <li className="flex gap-3"><span aria-hidden className="text-mint">▸</span>
                  When clearly winning they won {r.conversion.converted} of {r.conversion.winningGames}; when clearly losing they saved {r.conversion.saved} of {r.conversion.losingGames}.
                </li>
              )}
            </ul>
          </Panel>

          <Panel title="6. Practise" hint={`Positions right after their mistakes where you would have the ${you} pieces. Solve them before the game.`}
            aside={puzzles.length > 0 ? <button onClick={() => go("training", { p: puzzles[0].id })} className="rounded-md bg-mint px-3 py-1.5 text-xs font-semibold text-on-mint hover:bg-mint-strong print:hidden">Start</button> : undefined}>
            {!r.deep ? <p className="text-sm text-muted">Puzzles are still being prepared.</p> : puzzles.length === 0 ? (
              <p className="text-sm text-muted">No puzzle with you as {you} in this report.</p>
            ) : (
              <p className="text-sm text-soft">
                {plural(puzzles.length, "puzzle")}: {puzzles.filter((p) => p.difficulty === "hard").length} hard, {puzzles.filter((p) => p.difficulty === "medium").length} medium,{" "}
                {puzzles.filter((p) => p.difficulty === "easy").length} easy; {puzzles.filter((p) => p.phase === "endgame").length} from endgames.
              </p>
            )}
          </Panel>

          <details className="rounded-xl border border-line bg-panel p-4 print:hidden">
            <summary className="cursor-pointer text-sm font-semibold">Optional: a written plan from the assistant</summary>
            <p className="mb-3 mt-1 text-xs text-muted">Uses the language-model assistant service when it is running. It writes from the same report numbers; the sections above do not depend on it.</p>
            <PrepPanel scoutId={scoutId} opponent={name} />
          </details>
        </>
      )}
    </div>
  );
}

function LineList({ lines, empty, onOpen }: { lines: LineToPrepare[]; empty: string; onOpen: (l: LineToPrepare) => void }) {
  if (lines.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ol className="flex flex-col gap-2 text-sm">
      {lines.map((l) => (
        <li key={l.path.map((p) => p.uci).join(" ")}>
          <button onClick={() => onOpen(l)} className="w-full rounded-lg bg-raised/60 px-3 py-2 text-left hover:bg-raised">
            <span className="font-semibold">{movesText(l.path.map((p) => p.san!))}</span>
            <span className="tabular mt-0.5 block text-xs text-soft">
              {plural(l.games, "game")} · they score {pct(l.score)} <span className="text-faint">({pct(l.low)}–{pct(l.high)})</span> vs {pct(l.baseline)} usually
              {l.games < 10 && <> · <Badge tone="warn">small sample</Badge></>}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/** Their answers to your first moves (they have Black), or their first moves (they have White). */
function ExpectList({ root, theirs, onOpen }: { root: TreeNode; theirs: Colour; onOpen: (path: TreeNode[]) => void }) {
  const rows: { path: TreeNode[]; label: string; n: number; of: number; s: number | null }[] = [];
  if (theirs === "white") {
    for (const c of (root.c ?? []).slice(0, 4)) rows.push({ path: [c], label: `1.${c.san}`, n: c.n, of: root.n, s: score(c.w, c.d, c.l) });
  } else {
    for (const you of (root.c ?? []).slice(0, 3)) {
      for (const c of (you.c ?? []).slice(0, 2)) rows.push({ path: [you, c], label: `1.${you.san} ${c.san}`, n: c.n, of: you.n, s: score(c.w, c.d, c.l) });
    }
  }
  if (rows.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1.5">
      {rows.map((row) => {
        const [lo, hi] = row.s === null ? [0, 1] : wilson(row.s, row.n);
        return (
          <li key={row.label}>
            <button onClick={() => onOpen(row.path)} className="flex w-full items-center gap-3 rounded-md px-2 py-1 text-left hover:bg-raised/60">
              <span className="w-24 shrink-0 font-semibold">{row.label}</span>
              <span className="tabular flex-1 text-xs text-muted">{row.n} of {row.of} games ({pct(row.n / row.of)})</span>
              <span className="tabular text-xs text-soft" title={`95% range ${pct(lo)}–${pct(hi)}`}>they score {row.s === null ? "–" : pct(row.s)}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
