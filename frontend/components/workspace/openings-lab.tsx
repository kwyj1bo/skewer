"use client";

import Link from "next/link";
import { Chess } from "chess.js";
import { useMemo } from "react";
import { Chessboard, type Arrow } from "react-chessboard";
import type { Report, TreeNode } from "@/lib/types";
import { ago } from "@/lib/stats";
import { ARROW_GOOD, ARROW_GOOD_SOFT, BOARD_SQUARES } from "@/lib/board-theme";
import { linesToPrepare, mainLine, movesText, walk, type Path } from "@/lib/tree";
import { Badge, Empty, Panel, ScoreWithCI, Segmented, WDLBar } from "@/components/ui/kit";
import { OpeningTable, pct } from "@/components/report/parts";
import { useTab } from "./workspace";

type Colour = "white" | "black";

export default function OpeningsLab({ report: r, scoutId }: { report: Report; scoutId: string }) {
  const [, go, params] = useTab();
  const theirs: Colour = params.get("as") === "black" ? "black" : "white";
  const ucis = useMemo(() => (params.get("line") ?? "").split(" ").filter(Boolean), [params]);
  const name = r.player.username;

  const root = r.tree?.[theirs];
  const path = useMemo(() => (root ? walk(root, ucis) : []), [root, ucis]);
  const node: TreeNode | undefined = path.length ? path[path.length - 1] : root;
  const fen = useMemo(() => {
    const g = new Chess();
    for (const p of path) g.move(p.uci!);
    return g.fen();
  }, [path]);
  const theyMove = (path.length % 2 === 0) === (theirs === "white");

  const setLine = (next: string[], as: Colour = theirs) => go("openings", { as, ...(next.length ? { line: next.join(" ") } : {}) });
  const openChild = (c: TreeNode) => setLine([...path.map((p) => p.uci!), c.uci!]);

  if (!root) {
    return <Empty>This report was built before the opening tree existed. Start a new scout of {name} to explore their openings move by move.</Empty>;
  }

  const children = node?.c ?? [];
  const arrows: Arrow[] = children.slice(0, 3).map((c, i) => ({
    startSquare: c.uci!.slice(0, 2), endSquare: c.uci!.slice(2, 4),
    color: i === 0 ? ARROW_GOOD : ARROW_GOOD_SOFT,
  }));
  const youAre: Colour = theirs === "white" ? "black" : "white";
  const prep = linesToPrepare(root);
  const main = mainLine(root);
  // A move first played in the last 30 days of the report is new in their repertoire.
  const recentFrom = r.to ? new Date(r.to).getTime() - 30 * 86_400_000 : null;
  const isNew = (c: TreeNode) => recentFrom !== null && !!c.first && new Date(c.first).getTime() >= recentFrom && (r.from ? new Date(r.from).getTime() < recentFrom : false);
  const practise = `/board?${new URLSearchParams({ fen, player: String(r.player.id), name, color: theirs, tc: r.timeClass, scout: scoutId })}`;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented label="Their colour" value={theirs} onChange={(v) => setLine([], v)}
          options={[{ value: "white", label: `${name} has White (${root === r.tree!.white ? root.n : r.tree!.white.n})` },
            { value: "black", label: `${name} has Black (${r.tree!.black.n})` }]} />
        <p className="text-xs text-muted">From {r.gamesAnalysed} games in this report · first 8 moves · lines seen in 2+ games</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,460px)_minmax(0,1fr)]">
        <div className="flex flex-col gap-3">
          <div className="aspect-square w-full overflow-hidden rounded-lg">
            <Chessboard options={{
              id: "openings-lab", position: fen, boardOrientation: youAre, arrows, allowDragging: true,
              onPieceDrop: ({ sourceSquare, targetSquare }) => {
                if (!targetSquare) return false;
                const c = children.find((x) => x.uci!.startsWith(sourceSquare + targetSquare));
                if (c) openChild(c);
                return !!c;
              },
              ...BOARD_SQUARES,
            }} />
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <button onClick={() => setLine([])} disabled={!path.length} className="rounded-md bg-raised px-3 py-1.5 font-semibold disabled:opacity-40">Start</button>
            <button onClick={() => setLine(path.slice(0, -1).map((p) => p.uci!))} disabled={!path.length}
              className="rounded-md bg-raised px-3 py-1.5 font-semibold disabled:opacity-40" aria-label="Back one move">← Back</button>
            <Link href={practise} className="ml-auto rounded-md bg-mint px-3 py-1.5 font-semibold text-on-mint hover:bg-mint-strong">
              Practise from here
            </Link>
          </div>
          <p className="min-h-5 text-sm text-soft">
            {path.length === 0 ? "Starting position." : movesText(path.map((p) => p.san!))}
          </p>
        </div>

        <Panel title={theyMove ? `What ${name} plays here` : `What their opponents played here`}
          hint={node && `${node.n} games reached this position · ${name} scored ${pct((node.w + node.d / 2) / node.n)} from here${node.last ? ` · last seen ${ago(node.last)}` : ""}`}>
          {children.length === 0 ? (
            <p className="text-sm text-muted">No move here was played in 2 or more games. Go back, or practise from here against their bot.</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="text-left text-[11px] uppercase tracking-wider text-muted">
                <tr>
                  <th className="pb-1 font-normal">Move</th>
                  <th className="pb-1 text-right font-normal">Games</th>
                  <th className="hidden pb-1 pl-3 font-normal sm:table-cell">Their results</th>
                  <th className="pb-1 text-right font-normal">Their score</th>
                  <th className="hidden pb-1 text-right font-normal md:table-cell">Last</th>
                </tr>
              </thead>
              <tbody>
                {children.map((c) => (
                  <tr key={c.uci} onClick={() => openChild(c)} className="cursor-pointer border-t border-line hover:bg-raised/60">
                    <td className="py-2 pr-2">
                      <button className="font-semibold text-fg hover:text-mint" onClick={(e) => { e.stopPropagation(); openChild(c); }}>
                        {movesText([c.san!], path.length).split(" ").pop()}
                      </button>
                      {isNew(c) && <span className="ml-2"><Badge tone="warn" title={`First played ${new Date(c.first!).toLocaleDateString()}`}>new</Badge></span>}
                    </td>
                    <td className="tabular text-right">{c.n}<span className="ml-1 text-xs text-faint">{pct(c.n / node!.n)}</span></td>
                    <td className="hidden w-32 pl-3 sm:table-cell"><WDLBar w={c.w} d={c.d} l={c.l} /></td>
                    <td className="text-right"><ScoreWithCI w={c.w} d={c.d} l={c.l} /></td>
                    <td className="hidden text-right text-xs text-faint md:table-cell">{ago(c.last)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {node?.g && node.g.length > 0 && path.length > 0 && (
            <p className="mt-3 text-xs text-muted">
              Example games: {node.g.slice(0, 3).map((id, i) => (
                <button key={id} onClick={() => go("games", { game: String(id) })} className="mr-2 text-mint hover:underline">#{i + 1}</button>
              ))}
            </p>
          )}
        </Panel>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Panel title="Lines to prepare"
          hint={`Positions ${name} reaches in 4+ games and scores worse in than their ${pct((root.w + root.d / 2) / root.n)} overall with ${theirs}. Ranked by how often they get there × how much worse they do, with small samples pulled towards their overall score.`}>
          {prep.length === 0 ? <p className="text-sm text-muted">No line with 4+ games where they do worse than usual.</p> : (
            <ol className="flex flex-col gap-2 text-sm">
              {prep.map((l) => (
                <li key={l.path.map((p) => p.uci).join(" ")}>
                  <button onClick={() => setLine(l.path.map((p) => p.uci!))} className="w-full rounded-lg bg-raised/60 px-3 py-2 text-left hover:bg-raised">
                    <span className="font-semibold">{movesText(l.path.map((p) => p.san!))}</span>
                    <span className="mt-0.5 block text-xs text-soft">
                      {l.games} games ({pct(l.reach)} of their {theirs} games) · they score {pct(l.score)}
                      <span className="text-faint"> ({pct(l.low)}–{pct(l.high)})</span>
                      {l.games < 10 && <> · <Badge tone="warn">small sample</Badge></>}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          )}
        </Panel>
        <Panel title="Their main line" hint="The most played move at each step, while it has 3+ games.">
          {main.length === 0 ? <p className="text-sm text-muted">No move repeated in 3+ games.</p> : (
            <button onClick={() => setLine(main.map((p) => p.uci!))} className="w-full rounded-lg bg-raised/60 px-3 py-2 text-left text-sm hover:bg-raised">
              <span className="font-semibold">{movesText(main.map((p) => p.san!))}</span>
              <span className="mt-0.5 block text-xs text-soft">
                reached in {main[main.length - 1].n} games · they score {pct((main[main.length - 1].w + main[main.length - 1].d / 2) / main[main.length - 1].n)}
              </span>
            </button>
          )}
        </Panel>
      </div>

      <Panel title={`Opening families, ${name} with ${theirs}`} hint="Named by position from the lichess-org openings list, so transpositions land in the same family. Accuracy is their average over whole games in that family.">
        <OpeningTable rows={theirs === "white" ? r.openingsAsWhite : r.openingsAsBlack} />
      </Panel>
    </div>
  );
}

export type { Path };
