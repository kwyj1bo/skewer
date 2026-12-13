"use client";

import type { Report } from "@/lib/types";
import { Panel, ScoreWithCI, Stat, WDLBar } from "@/components/ui/kit";
import { Fact, PatternsView, PriorityList, ShareBars, pct, plural, total } from "@/components/report/parts";
import { useTab } from "./workspace";
import LineList from "./line-list";
import { linesToPrepare, strongLines, type LineToPrepare } from "@/lib/tree";

export default function Overview({ report: r }: { report: Report; scoutId: string }) {
  const [, go] = useTab();
  const pick = (gameId: number, ply: number) => go("mistakes", { m: `${gameId}-${ply}` });
  const openLine = (as: "white" | "black", l: LineToPrepare) => go("openings", { as, line: l.path.map((p) => p.uci!).join(" ") });
  const inReport = (g: number, p: number) => r.mistakes.some((m) => m.gameId === g && m.ply === p);
  const pressureMoves = r.clock.movesUnderPressure;
  const normalMoves = r.clock.movesWithClock - pressureMoves;

  return (
    <div className="flex flex-col gap-6">
      <section className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Score" value={pct(r.overall.score)} sub={`+${r.overall.wins} =${r.overall.draws} −${r.overall.losses}`} />
        <Stat label="As White" value={pct(r.asWhite.score)} sub={`${plural(r.asWhite.games, "game")} · ${pct(r.asWhite.scoreLow)}–${pct(r.asWhite.scoreHigh)}`} />
        <Stat label="As Black" value={pct(r.asBlack.score)} sub={`${plural(r.asBlack.games, "game")} · ${pct(r.asBlack.scoreLow)}–${pct(r.asBlack.scoreHigh)}`} />
        <Stat label="Accuracy" value={r.accuracy !== undefined ? `${r.accuracy}` : "–"}
          sub={r.scoredMoves !== undefined ? `${r.scoredMoves.toLocaleString()} moves scored` : `${r.gamesWithEval} games with evals`} />
        <Stat label="Opponents" value={r.avgOpponentRating ? `${r.avgOpponentRating}` : "–"} sub="average rating" />
      </section>

      <Panel title="What stands out" hint="Each line is computed from this report's games and is shown only when the sample is large enough. Nothing here is guessed.">
        {r.insights.length === 0 ? (
          <p className="text-sm text-muted">No finding passes the sample-size checks. With few games, look at the Openings and Mistakes tabs directly.</p>
        ) : (
          <ul className="flex flex-col gap-2 text-sm">
            {r.insights.map((s) => (
              <li key={s} className="flex gap-3 rounded-lg bg-raised/60 px-3 py-2.5"><span aria-hidden className="text-mint">▸</span>{s}</li>
            ))}
          </ul>
        )}
      </Panel>

      {r.byRatingGap && r.byRatingGap.some((b) => b.record.games > 0) && (
        <Panel title="By rating difference" hint="Their results by the opponent's rating minus theirs, both at the time of the game.">
          <table className="w-full text-sm">
            <tbody>
              {r.byRatingGap.map((b) => (
                <tr key={b.label} className="border-t border-line first:border-0">
                  <td className="py-1.5 pr-3 text-soft">Opponent {b.label}</td>
                  <td className="tabular w-20 text-right text-xs text-muted">{plural(b.record.games, "game")}</td>
                  <td className="w-40 px-3"><WDLBar w={b.record.wins} d={b.record.draws} l={b.record.losses} /></td>
                  <td className="w-28 text-right"><ScoreWithCI w={b.record.wins} d={b.record.draws} l={b.record.losses} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}

      {r.tree ? (
        <div className="grid gap-6 md:grid-cols-2">
          <Panel title="Lines to aim for" hint="Positions they reach in 4+ games and score worse in than the ratings predict. Same ranking as the Openings lab and Battle plan.">
            <ColourLines report={r} kind="aim" onOpen={openLine} />
          </Panel>
          <Panel title="Lines to be careful in" hint="Positions where they score better than the ratings predict.">
            <ColourLines report={r} kind="careful" onOpen={openLine} />
          </Panel>
        </div>
      ) : (
        <div className="grid gap-6 md:grid-cols-2">
          <Panel title="Lines to steer into" hint="Opening families they reach and score badly in. Confidence comes from the 95% interval on their score: low means it could easily be luck.">
            <PriorityList items={r.priorities} empty="No family with 3+ games where they score under 50%." />
          </Panel>
          <Panel title="Lines to avoid" hint="Families where they score over 60%.">
            <PriorityList items={r.avoid} empty="No family with 3+ games where they score over 60%." />
          </Panel>
        </div>
      )}

      <div className="grid gap-6 md:grid-cols-2">
        <Panel title="First move as White">
          <ShareBars items={r.repertoire.firstMoveAsWhite.map((m) => ({ label: `1.${m.move}`, share: m.share, note: `${plural(m.games, "game")}, ${pct(m.score)}` }))} />
        </Panel>
        <Panel title="Replies as Black">
          {Object.keys(r.repertoire.repliesAsBlack).length === 0 && <p className="text-sm text-muted">No games as Black.</p>}
          {Object.entries(r.repertoire.repliesAsBlack).sort((a, b) => total(b[1]) - total(a[1])).slice(0, 3).map(([w, replies]) => (
            <div key={w} className="mb-3 last:mb-0">
              <p className="mb-1 text-xs text-muted">After 1.{w} ({plural(total(replies), "game")})</p>
              <ShareBars items={replies.slice(0, 3).map((m) => ({ label: `1...${m.move}`, share: m.share, note: `${plural(m.games, "game")}, ${pct(m.score)}` }))} />
            </div>
          ))}
        </Panel>
      </div>

      {(
        <Panel title="Errors by phase" hint="Mistakes and blunders per 100 of their scored moves. Opening moves are often memorised, so a low opening rate says little about skill.">
          <div className="grid gap-3 md:grid-cols-3">
            {r.phases.map((p) => (
              <div key={p.phase} className="rounded-lg bg-raised/60 p-3">
                <p className="text-[11px] uppercase tracking-widest text-muted">{p.phase}</p>
                <p className="tabular mt-1 text-2xl font-bold">{p.errorsPer100}<span className="ml-1 text-xs font-normal text-muted">per 100 moves</span></p>
                <p className="tabular text-xs text-soft">{p.mistakes} mistakes · {p.blunders} blunders · {p.moves.toLocaleString()} moves · accuracy {p.accuracy ?? "–"}</p>
              </div>
            ))}
          </div>
        </Panel>
      )}

      <div className="grid gap-6 md:grid-cols-2">
        <Panel title="Clock" hint="Little time left = under 30 seconds, or under 10% of the starting time.">
          {r.clock.movesWithClock === 0 ? <p className="text-sm text-muted">These games have no clock data.</p> : (
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <Fact k={`Error rate, little time (${pressureMoves} moves)`} v={pct(r.clock.errorRateUnderPressure)} />
              <Fact k={`Error rate, otherwise (${normalMoves.toLocaleString()} moves)`} v={pct(r.clock.errorRateNormal)} />
              <Fact k="Games with little time left" v={`${r.clock.gamesInTimeTrouble} of ${r.gamesAnalysed}`} />
              <Fact k="Losses on time" v={`${r.clock.lossesOnTime} of ${r.overall.losses}`} />
            </dl>
          )}
        </Panel>
        <Panel title="Winning and losing positions" hint="Clearly winning or losing = an engine score of ±3 pawns after move 5.">
          <dl className="grid grid-cols-2 gap-2 text-sm">
            <Fact k="Won when clearly winning" v={r.conversion.winningGames ? `${r.conversion.converted} of ${r.conversion.winningGames}` : "–"} />
            <Fact k="Saved when clearly losing" v={r.conversion.losingGames ? `${r.conversion.saved} of ${r.conversion.losingGames}` : "–"} />
            {Object.entries(r.endings).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([k, v]) => <Fact key={k} k={`Ended by ${k}`} v={`${v}`} />)}
          </dl>
        </Panel>
      </div>

      <Panel title="Tactical patterns in their mistakes"
        hint="A network trained on Lichess puzzles labels each mistake with the tactic they missed (before their move) and the one they allowed (after it). Labels are model output, calibrated per theme; the multiplier compares with other scouted players.">
        <PatternsView p={r.patterns} onPick={pick} inReport={inReport} />
      </Panel>
    </div>
  );
}

function ColourLines({ report: r, kind, onOpen }: { report: Report; kind: "aim" | "careful"; onOpen: (as: "white" | "black", l: LineToPrepare) => void }) {
  const pick = kind === "aim" ? linesToPrepare : strongLines;
  return (
    <div className="flex flex-col gap-4">
      {(["black", "white"] as const).map((theirs) => (
        <div key={theirs}>
          <p className="mb-1.5 text-xs text-muted">You have {theirs === "black" ? "White" : "Black"} (they have {theirs})</p>
          <LineList lines={pick(r.tree![theirs], { limit: 3 })} onOpen={(l) => onOpen(theirs, l)}
            empty={kind === "aim" ? "No line where they do clearly worse than expected." : "No line where they do clearly better than expected."} />
        </div>
      ))}
    </div>
  );
}
