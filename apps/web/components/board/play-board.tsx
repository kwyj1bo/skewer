"use client";

import { ChevronLeft, ChevronRight, Download, FlipVertical2, SkipBack, SkipForward } from "lucide-react";
import { Chess } from "chess.js";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chessboard, type Arrow } from "react-chessboard";
import { api } from "@/lib/api";
import AssistantPanel from "@/components/assistant/assistant-panel";
import { formatEval, fullFen, playUci, replayGame, sideToMove, whiteShare } from "@/lib/chess";
import type { Phase } from "@/lib/bot/guard";
import { choosePracticeMove } from "@/lib/bot/practice-policy";
import { predict, type Prediction } from "@/lib/bot/model";
import { humanPrediction, humanReply } from "@/lib/bot/human-policy";
import type { BotInfo, BookMove, EngineLine } from "@/lib/types";
import { modelCalibration } from "@/lib/opponent";

export type Opponent = {
  playerId: number;
  username: string;
  /** The colour the scouted player has on this board. */
  color: "white" | "black";
  timeClass?: string;
  /** When set, their book is limited to the games of this report. */
  scoutId?: string;
  /** Require the personal network rather than a general stand-in. */
  personalOnly?: boolean;
  practiceMode?: "human" | "calibrated" | "prepared" | "raw";
  modelFamily?: "resnet" | "maia3";
  searchBudgetMs?: number;
  modelSnapshot?: BotInfo;
};

type Node = { fen: string; san?: string; uci?: string; by?: "you" | "book" | "bot" | "engine" };

const BANDS = ["1100", "1500", "1900"] as const;
const uciOf = (m: { from: string; to: string; promotion?: string }) => m.from + m.to + (m.promotion ?? "");

type Props = {
  initialFen: string;
  orientation?: "white" | "black";
  opponent?: Opponent;
  /** Arrows for the first position, e.g. the move played (red) and the better move (green). */
  hintArrows?: Arrow[];
  startInPlayMode?: boolean;
  /** Shows the assistant under the board, with the scout it may read. */
  assistant?: { scoutId?: string; rating?: number };
};

const GREEN = "rgba(29, 213, 160, 0.85)";

/**
 * An interactive board. "Analyse" mode lets you move both sides with the
 * engine running. "Play" mode lets you play against the scouted opponent:
 * human simulation samples a neural policy trained to predict their moves.
 * Explicit guided practice can use historical preferences and Stockfish checks.
 * Human simulation never uses those overrides, even when analysis is visible.
 */
export default function PlayBoard({ initialFen, orientation = "white", opponent, hintArrows, startInPlayMode, assistant }: Props) {
  const start = fullFen(initialFen);
  const [line, setLine] = useState<Node[]>([{ fen: start }]);
  const [cursor, setCursor] = useState(0);
  const [mode, setMode] = useState<"analyse" | "play">(startInPlayMode && opponent ? "play" : "analyse");
  const [showEngine, setShowEngine] = useState(!startInPlayMode);
  const [engine, setEngine] = useState<{ fen: string; lines: EngineLine[] } | null>(null);
  const [book, setBook] = useState<{ fen: string; moves: BookMove[]; total: number } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [status, setStatus] = useState<string>("");
  const [thinking, setThinking] = useState(false);
  const [replyAttempt, setReplyAttempt] = useState(0);
  const [botInfo, setBotInfo] = useState<BotInfo | null>(opponent?.modelSnapshot ?? null);
  const [band, setBand] = useState<(typeof BANDS)[number]>("1500");
  const [human, setHuman] = useState<{ fen: string; url: string; pred: Prediction } | null>(null);
  const [showHuman, setShowHuman] = useState(!startInPlayMode);
  const [flipped, setFlipped] = useState(false);

  // Which network plays for the opponent (or for "a player of this rating").
  const modelUrl = opponent ? (botInfo?.modelUrl ?? (botInfo?.baseModel.startsWith("base-") ? `/models/${botInfo.baseModel}.onnx` : null)) : `/models/base-${band}.onnx`;
  const temperature = botInfo?.bot?.temperature ?? 1;
  const historyUrl = botInfo?.historyUrl;
  const maiaModel = (botInfo?.bot?.baseModel ?? botInfo?.baseModel)?.startsWith("maia3-");
  const modelLabel = opponent
    ? botInfo?.bot?.personal ? `${opponent.username}'s ${botInfo.bot.metrics?.historyScope === "full_public" ? "personal" : "partial personal"} model`
      : maiaModel ? `Generic Maia-3 ${(botInfo?.bot?.baseModel ?? botInfo?.baseModel)?.split("-").at(-1)?.toUpperCase()}` : `a ${botInfo?.baseModel.replace("base-", "")}-band ResNet`
    : `a ${band}-level player`;

  const fen = line[cursor].fen;
  // The position on screen now. An async reply checks it before playing, so
  // a reply that arrives after Reset or navigation is dropped, not applied
  // to the old line.
  const fenNow = useRef(fen);
  useEffect(() => { fenNow.current = fen; }, [fen]);
  const game = useMemo(() => replayGame(start, line.slice(1, cursor + 1).map((node) => node.uci!)), [start, line, cursor]);
  const turn = sideToMove(fen);
  const atEnd = cursor === line.length - 1;
  const gameOver = game.isGameOver();
  const conditioning = botInfo?.bot?.metrics?.conditioning;
  const ratings = useMemo(() => conditioning ? {
    selfElo: turn === opponent?.color ? conditioning.selfElo : conditioning.opponentElo,
    opponentElo: turn === opponent?.color ? conditioning.opponentElo : conditioning.selfElo,
  } : undefined, [conditioning, turn, opponent?.color]);
  const humanSimulation = opponent?.modelFamily === "maia3" || maiaModel
    || opponent?.practiceMode === "human" || opponent?.practiceMode === "raw" || opponent?.practiceMode === undefined;

  const push = useCallback((uci: string, by: Node["by"]) => {
    const g = new Chess(line[cursor].fen);
    const mv = playUci(g, uci);
    if (!mv) return false;
    const next = [...line.slice(0, cursor + 1), { fen: g.fen(), san: mv.san, uci: mv.lan, by }];
    setLine(next);
    setCursor(next.length - 1);
    setSelected(null);
    return true;
  }, [line, cursor]);

  // Engine lines for the current position (debounced, cancelled on change).
  useEffect(() => {
    if (!showEngine || gameOver) return;
    const ctl = new AbortController();
    const t = setTimeout(() => {
      api.analyse(fen, 3, 500, ctl.signal)
        .then((r) => setEngine({ fen, lines: r.lines }))
        .catch(() => {});
    }, 250);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [fen, showEngine, gameOver]);

  // The opponent's book for the current position.
  useEffect(() => {
    if (!opponent) return;
    let live = true;
    api.book(opponent.playerId, fen, opponent.timeClass, opponent.scoutId)
      .then((r) => live && setBook({ fen, moves: r.moves, total: r.total }))
      .catch(() => live && setBook({ fen, moves: [], total: 0 }));
    return () => { live = false; };
  }, [fen, opponent]);

  // Bot / model info for the opponent; refreshes while training runs.
  useEffect(() => {
    if (!opponent) return;
    if (opponent.modelSnapshot) {
      setBotInfo(opponent.modelSnapshot);
      return;
    }
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    let started = false;
    const load = (): Promise<void> => api.bot(opponent.playerId, opponent.timeClass, opponent.modelFamily).then((b) => {
      if (!live) return;
      setBotInfo(b);
      if (!b.bot && !b.job && !started) {
        // Nobody has trained this player's bot yet: start now, so the next game plays like them.
        started = true;
        void api.trainBot(opponent.playerId, opponent.timeClass, true, opponent.modelFamily).then(load).catch(() => {});
        return;
      }
      if (b.job && (b.job.status === "queued" || b.job.status === "running")) timer = setTimeout(load, 5000);
    }).catch(() => {
      if (live) setStatus("Could not load opponent model information. Reload this page to retry.");
    });
    void load();
    return () => { live = false; clearTimeout(timer); };
  }, [opponent]);

  // The human-like view: what this kind of player would play here, and how often they win from here.
  useEffect(() => {
    if (!showHuman || gameOver || !modelUrl) return;
    let live = true;
    humanPrediction(modelUrl, game, { ratings, temperature, historyUrl })
      .then((pred) => live && setHuman({ fen, url: modelUrl, pred }))
      .catch((error) => { if (live) setStatus(error instanceof Error ? error.message : "Could not load the human policy."); });
    return () => { live = false; };
  }, [fen, game, gameOver, modelUrl, showHuman, ratings, temperature, historyUrl]);

  // In play mode, answer for the opponent when it is their move.
  useEffect(() => {
    if (mode !== "play" || !opponent || !atEnd || gameOver || turn !== opponent.color) {
      setThinking(false);
      return;
    }
    if (!humanSimulation && (!book || book.fen !== fen)) return;
    // Load the model and sampling settings before starting a checked reply.
    if (!botInfo) return;
    if (opponent.personalOnly && (!botInfo?.bot?.personal || !botInfo.modelUrl)) {
      setStatus("The personal model is unavailable. Change setup to retry or explicitly choose a stand-in.");
      return;
    }
    let cancelled = false;
    const ctl = new AbortController();
    setThinking(true);
    const go = async () => {
      const stale = () => cancelled || fenNow.current !== fen;
      try {
        if (humanSimulation) {
          if (!modelUrl) throw new Error("The opponent model is not ready yet.");
          const choice = await humanReply(modelUrl, game, { temperature, ratings, historyUrl: botInfo.historyUrl });
          if (stale()) return;
          if (!push(choice.move.lan, "bot")) throw new Error("The reply is no longer legal.");
          setStatus(`${modelLabel} played ${choice.move.san} (${Math.round(choice.probability * 100)}%${botInfo.historyUrl ? "" : " before temperature scaling"}). Human simulation: no opening override or Stockfish correction.`);
          return;
        }
        if (book) {
          const calibration = opponent.practiceMode === "calibrated" ? modelCalibration(botInfo) : undefined;
          if (opponent.practiceMode === "calibrated" && !calibration) throw new Error("The opponent calibration is not ready.");
          let preferences = book.moves.map((m) => ({ uci: m.uci, p: m.count / Math.max(1, book.total) }));
          // Calibration measured the exported network, so do not replace it with a report book.
          const fromBook = !calibration && preferences.length > 0;
          if (!fromBook) {
            if (!modelUrl) throw new Error("The opponent model is not ready yet.");
            const prediction = await predict(modelUrl, game, ratings);
            if (stale()) return;
            preferences = prediction.moves.map((m) => ({ uci: uciOf(m.move), p: m.p }));
          }
          const choice = await choosePracticeMove(game, preferences, {
            analyse: api.analyse, budgetMs: opponent.searchBudgetMs, temperature, signal: ctl.signal, calibration,
          });
          if (stale()) return;
          const by = choice.source === "engine" ? "engine" : fromBook && choice.source === "model" ? "book" : "bot";
          push(choice.uci, by);
          const source = choice.source === "rules" ? "Rules check: mate in one"
            : calibration ? choice.source === "engine" ? "Calibrated engine alternative" : "Calibrated opponent choice"
            : choice.source === "engine" ? "Stockfish correction"
            : fromBook ? "Historical style + Stockfish check" : "Learned style + Stockfish check";
          setStatus(`${source}: ${choice.san}.${choice.depth ? ` Search depth ${choice.depth}.` : ""} This is a guided rehearsal, not an exact copy of ${opponent.username}.`);
          return;
        }
        if (!stale()) setStatus("The move-prediction model could not reply. Change setup to retry. No engine move was substituted.");
      } catch {
        if (!stale()) setStatus(humanSimulation
          ? "The human model could not reply. Retry or change setup. No engine move was substituted."
          : "The opponent could not verify a reply. Retry the move or change setup to use human simulation. No unchecked move was played.");
      } finally {
        if (!cancelled) setThinking(false);
      }
    };
    void go();
    return () => { cancelled = true; ctl.abort(); };
  }, [mode, opponent, atEnd, gameOver, turn, book, fen, push, modelUrl, game, temperature, modelLabel, botInfo, replyAttempt, humanSimulation, ratings]);

  const canMove = (color: "white" | "black") => {
    if (mode === "analyse") return true;
    return atEnd && !thinking && opponent !== undefined && color !== opponent.color;
  };

  const tryMove = (from: string, to: string) => {
    const piece = game.get(from as never);
    if (!piece || !canMove(piece.color === "w" ? "white" : "black")) return false;
    const promo = piece.type === "p" && (to[1] === "8" || to[1] === "1") ? "q" : "";
    const ok = push(from + to + promo, "you");
    if (ok) setStatus("");
    return ok;
  };

  // Keyboard navigation through the line.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (["INPUT", "TEXTAREA", "SELECT"].includes((e.target as HTMLElement)?.tagName) || (e.target as HTMLElement)?.isContentEditable) return;
      if (e.key === "ArrowLeft") setCursor((c) => Math.max(0, c - 1));
      if (e.key === "ArrowRight") setCursor((c) => Math.min(line.length - 1, c + 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [line.length]);

  const lines = engine?.fen === fen ? engine.lines : [];
  const top = lines[0];
  const arrows: Arrow[] = cursor === 0 && hintArrows ? hintArrows
    : showEngine && top ? [{ startSquare: top.move.slice(0, 2), endSquare: top.move.slice(2, 4), color: GREEN }] : [];

  const squareStyles: Record<string, React.CSSProperties> = {};
  const last = line[cursor].uci;
  if (last) {
    squareStyles[last.slice(0, 2)] = { background: "rgba(255, 214, 90, 0.35)" };
    squareStyles[last.slice(2, 4)] = { background: "rgba(255, 214, 90, 0.45)" };
  }
  if (selected) {
    squareStyles[selected] = { background: "rgba(29, 213, 160, 0.45)" };
    for (const m of game.moves({ square: selected as never, verbose: true })) {
      squareStyles[m.to] = { background: "radial-gradient(circle, rgba(29,213,160,.55) 22%, transparent 24%)" };
    }
  }

  const share = top ? whiteShare(top.cp, top.mate) : 0.5;
  const humanPred = human && human.fen === fen && human.url === modelUrl ? human.pred : null;
  const bookMoves = book?.fen === fen ? book.moves : [];
  const boardOrientation = flipped ? (orientation === "white" ? "black" : "white") : orientation;
  const rows = moveRows(start, line);

  return (
    <div className="@container w-full">
      <div className="grid items-start gap-6 @4xl:grid-cols-[minmax(0,1fr)_minmax(300px,380px)]">
        {/* Board column: always square, never taller than the screen. */}
        <div className="flex min-w-0 flex-col gap-3 @4xl:sticky @4xl:top-6">
          <div className="mx-auto flex w-full max-w-[min(100%,calc(100svh-11rem),680px)] gap-2">
            {showEngine && (
              <div className="relative w-2.5 shrink-0 overflow-hidden rounded-full bg-line" title="Engine evaluation">
                <div className="absolute bottom-0 w-full rounded-full bg-[#eef2f1] transition-all duration-500"
                  style={{ height: `${(boardOrientation === "white" ? share : 1 - share) * 100}%` }} />
              </div>
            )}
            <div className="aspect-square min-w-0 flex-1 overflow-hidden rounded-sm">
              <Chessboard options={{
                id: "skewer-board",
                position: fen,
                boardOrientation,
                arrows,
                squareStyles,
                allowDrawingArrows: true,
                darkSquareStyle: { backgroundColor: "#637469" },
                lightSquareStyle: { backgroundColor: "#d7dcd2" },
                canDragPiece: ({ piece }) => canMove(piece.pieceType[0] === "w" ? "white" : "black"),
                onPieceDrop: ({ sourceSquare, targetSquare }) => !!targetSquare && tryMove(sourceSquare, targetSquare),
                onSquareClick: ({ square, piece }) => {
                  if (selected && selected !== square && tryMove(selected, square)) return;
                  setSelected(piece && canMove(piece.pieceType[0] === "w" ? "white" : "black") ? square : null);
                },
              }} />
            </div>
          </div>

          <div className="mx-auto flex w-full max-w-[min(100%,calc(100svh-11rem),680px)] items-center gap-1">
            <NavButton label="First move" disabled={cursor === 0} onClick={() => setCursor(0)}><SkipBack size={15} /></NavButton>
            <NavButton label="Previous move" disabled={cursor === 0} onClick={() => setCursor((c) => Math.max(0, c - 1))}><ChevronLeft size={18} /></NavButton>
            <NavButton label="Next move" disabled={atEnd} onClick={() => setCursor((c) => Math.min(line.length - 1, c + 1))}><ChevronRight size={18} /></NavButton>
            <NavButton label="Last move" disabled={atEnd} onClick={() => setCursor(line.length - 1)}><SkipForward size={15} /></NavButton>
            <NavButton label="Flip board" onClick={() => setFlipped((f) => !f)}><FlipVertical2 size={16} /></NavButton>
            <NavButton label="Export game PGN" disabled={cursor === 0} onClick={() => {
              const copy = new Chess(); copy.loadPgn(game.pgn());
              copy.setHeader("Event", "Skewer practice");
              copy.setHeader("White", opponent?.color === "white" ? opponent.username : "You");
              copy.setHeader("Black", opponent?.color === "black" ? opponent.username : "You");
              copy.setHeader("Result", game.isCheckmate() ? (game.turn() === "w" ? "0-1" : "1-0") : game.isDraw() ? "1/2-1/2" : "*");
              const url = URL.createObjectURL(new Blob([copy.pgn()], { type: "application/x-chess-pgn" }));
              const link = document.createElement("a"); link.href = url; link.download = "skewer-practice.pgn"; link.click();
              setTimeout(() => URL.revokeObjectURL(url), 1000);
            }}><Download size={15} /></NavButton>
            <span className="ml-auto font-mono text-sm text-soft">
              {gameOver ? describeEnd(game) : showEngine && top ? formatEval(top.cp, top.mate) : ""}
            </span>
          </div>
        </div>

        <aside className="flex min-w-0 flex-col gap-3 text-sm text-soft">
          <Panel>
            <div className="flex flex-wrap items-center gap-2">
              {opponent ? (
                <div className="flex rounded-full bg-ink p-0.5">
                  <Segment active={mode === "analyse"} onClick={() => setMode("analyse")}>Analyse</Segment>
                  <Segment active={mode === "play"} onClick={() => { setMode("play"); setStatus(`You have ${opponent.color === "white" ? "black" : "white"}. ${opponent.username} replies from their own games.`); }}>
                    Play vs {opponent.username}
                  </Segment>
                </div>
              ) : (
                <span className="text-xs font-semibold uppercase tracking-wider text-muted">Analysis</span>
              )}
              <button onClick={() => { setLine([{ fen: start }]); setCursor(0); setStatus(""); }}
                className="ml-auto rounded-full px-3 py-1 text-xs font-semibold text-muted hover:bg-raised hover:text-soft">
                Reset
              </button>
            </div>
            <div className="mt-3 flex gap-4 text-xs">
              <Toggle on={showEngine} onClick={() => setShowEngine((v) => !v)}>Engine</Toggle>
              <Toggle on={showHuman} onClick={() => setShowHuman((v) => !v)}>Human view</Toggle>
            </div>
            {(status || thinking) && (
              <p className="mt-3 rounded-md bg-ink px-3 py-2 text-fg">
                {thinking ? `${opponent?.username} is thinking…` : status}
              </p>
            )}
          </Panel>

          {opponent && mode === "analyse" && <BotPanel info={botInfo} name={opponent.username} onTrain={() => api.trainBot(opponent.playerId, opponent.timeClass).then(() => api.bot(opponent.playerId, opponent.timeClass)).then(setBotInfo).catch(() => {})} />}
          {opponent && mode === "analyse" && (
            <Panel title={`${opponent.username}'s choices here`}>
              {turn !== opponent.color ? (
                <p className="text-muted">Your move. Their replies from real games show up after it.</p>
              ) : bookMoves.length === 0 ? (
                <p className="text-muted">They never reached this position in the scouted games.</p>
              ) : (
                <table className="w-full">
                  <tbody>
                    {bookMoves.slice(0, 6).map((m) => (
                      <tr key={m.uci} className="border-b border-line last:border-0">
                        <td className="py-1 font-semibold text-[#eef2f1]">
                          <button onClick={() => push(m.uci, "book")} className="hover:text-mint disabled:hover:text-inherit">{m.san}</button>
                        </td>
                        <td className="py-1 text-right">{m.count} {m.count === 1 ? "game" : "games"}</td>
                        <td className="py-1 text-right">{Math.round(m.score * 100)}% score</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          )}

          {mode === "play" && opponent && botInfo && atEnd && !gameOver && turn === opponent.color && !thinking && status && (
            <button className="secondary-action" onClick={() => setReplyAttempt((n) => n + 1)}>Retry opponent move</button>
          )}

          <Panel title="Moves">
            {rows.length === 0 ? (
              <p className="text-faint">Move a piece to start. ← and → step through the line.</p>
            ) : (
              <ol className="grid max-h-56 grid-cols-[2.5rem_1fr_1fr] overflow-y-auto font-mono text-[13px]">
                {rows.map((r) => (
                  <li key={r.no} className="contents">
                    <span className="py-0.5 text-faint">{r.no}.</span>
                    {[r.white, r.black].map((ply, k) => ply ? (
                      <button key={k} onClick={() => setCursor(ply.index)}
                        className={`justify-self-start rounded px-1.5 py-0.5 text-left ${cursor === ply.index ? "bg-mint text-on-mint" : "hover:bg-raised"} ${ply.node.by === "book" ? "underline decoration-mint/60 underline-offset-2" : ""}`}>
                        {ply.node.san}
                      </button>
                    ) : <span key={k} className="px-1.5 py-0.5 text-faint">{k === 0 ? "…" : ""}</span>)}
                  </li>
                ))}
              </ol>
            )}
            {opponent && <p className="mt-2 text-xs text-faint">Underlined moves came from {opponent.username}&apos;s real games.</p>}
          </Panel>

          {showEngine && (
            <Panel title="Engine" aside={top ? `depth ${top.depth}` : undefined}>
              {lines.length === 0 && !gameOver && <p className="text-muted">Analysing…</p>}
              <ul className="space-y-1">
                {lines.map((l, i) => (
                  <li key={`${i}-${l.move}`} className="flex gap-3">
                    <span className="w-12 shrink-0 font-mono font-semibold text-[#eef2f1]">{formatEval(l.cp, l.mate)}</span>
                    <button className="truncate text-left font-mono text-[13px] hover:text-mint" onClick={() => mode === "analyse" && push(l.move, "you")}
                      title={mode === "analyse" ? "Play this move" : undefined}>
                      {(l.pvSan ?? [l.san]).slice(0, 8).join(" ")}
                    </button>
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          {showHuman && (
            <Panel title={`Human view: ${modelLabel}`} aside={!opponent ? (
              <span className="flex gap-1 normal-case">
                {BANDS.map((b) => (
                  <button key={b} onClick={() => setBand(b)} className={`rounded px-1.5 ${band === b ? "bg-mint text-on-mint" : "bg-ink"}`}>{b}</button>
                ))}
              </span>
            ) : undefined}>
              {humanPred ? (
                <>
                  {!maiaModel && <WDLBar wdl={humanPred.wdl} turn={turn} />}
                  <ul className="mt-2 space-y-0.5">
                    {humanPred.moves.slice(0, 4).map((m) => (
                      <li key={uciOf(m.move)} className="flex items-center gap-2">
                        <button className="w-14 text-left font-mono font-semibold text-[#eef2f1] hover:text-mint" onClick={() => mode === "analyse" && push(uciOf(m.move), "you")}>{m.move.san}</button>
                        <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink"><span className="block h-full bg-muted" style={{ width: `${m.p * 100}%` }} /></span>
                        <span className="w-10 text-right text-xs">{Math.round(m.p * 100)}%</span>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-xs text-faint">{maiaModel
                    ? `${historyUrl ? "Neural + historical probabilities after neural temperature scaling." : "Learned neural move probabilities before temperature scaling."} Outcome predictions are hidden because personal-model outcomes have not been calibrated.`
                    : "Moves this kind of player tends to choose, and how games from here usually end. Not the engine's opinion."}</p>
                </>
              ) : !gameOver && <p className="text-muted">Loading model…</p>}
            </Panel>
          )}

          {assistant && <AssistantPanel fen={fen} previousFen={line[cursor - 1]?.fen} lastMove={line[cursor]?.uci} scoutId={assistant.scoutId} rating={assistant.rating} opponent={opponent} />}
        </aside>
      </div>
    </div>
  );
}

type Ply = { index: number; node: Node };

/** Groups the line into numbered rows ("12. Nf3 Nc6"), starting from the start position's move number. */
function moveRows(start: string, line: Node[]): { no: number; white?: Ply; black?: Ply }[] {
  const parts = start.split(" ");
  let no = Number(parts[5]) || 1;
  let white = parts[1] !== "b";
  const rows: { no: number; white?: Ply; black?: Ply }[] = [];
  for (let i = 1; i < line.length; i++) {
    if (white || rows.length === 0) rows.push({ no });
    const row = rows[rows.length - 1];
    if (white) row.white = { index: i, node: line[i] };
    else { row.black = { index: i, node: line[i] }; no++; }
    white = !white;
  }
  return rows;
}

function Panel({ title, aside, children }: { title?: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-raised bg-panel p-3">
      {title && (
        <h3 className="mb-2 flex items-center justify-between gap-2 text-xs font-semibold uppercase tracking-wider text-muted">
          <span className="truncate">{title}</span>
          {aside && <span className="shrink-0 font-normal normal-case text-faint">{aside}</span>}
        </h3>
      )}
      {children}
    </section>
  );
}

function Segment({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick}
      className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${active ? "bg-mint text-on-mint" : "text-soft hover:text-white"}`}>
      {children}
    </button>
  );
}

function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button role="switch" aria-checked={on} onClick={onClick} className="flex items-center gap-2 text-soft">
      <span className={`relative h-4 w-7 rounded-full transition-colors ${on ? "bg-mint" : "bg-line"}`}>
        <span className={`absolute top-0.5 h-3 w-3 rounded-full bg-white transition-all ${on ? "left-3.5" : "left-0.5"}`} />
      </span>
      {children}
    </button>
  );
}

function NavButton({ label, disabled, onClick, children }: { label: string; disabled?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button aria-label={label} title={label} disabled={disabled} onClick={onClick}
      className="grid h-8 w-10 place-items-center rounded-md bg-panel text-soft hover:bg-line disabled:opacity-35 disabled:hover:bg-panel">
      {children}
    </button>
  );
}


function WDLBar({ wdl, turn }: { wdl: [number, number, number]; turn: "white" | "black" }) {
  const [loss, draw, win] = wdl;
  const who = turn === "white" ? "White" : "Black";
  return (
    <div>
      <div className="flex h-2 overflow-hidden rounded-full">
        <span className="bg-mint" style={{ width: `${win * 100}%` }} />
        <span className="bg-muted" style={{ width: `${draw * 100}%` }} />
        <span className="bg-[#eb6150]" style={{ width: `${loss * 100}%` }} />
      </div>
      <p className="mt-1 text-xs">{who} to move wins {Math.round(win * 100)}%, draws {Math.round(draw * 100)}%, loses {Math.round(loss * 100)}%</p>
    </div>
  );
}

function BotPanel({ info, name, onTrain }: { info: BotInfo | null; name: string; onTrain: () => void }) {
  if (!info) return null;
  const busy = info.job && (info.job.status === "queued" || info.job.status === "running");
  const m = info.bot?.metrics;
  return (
    <section className="rounded-lg border border-raised bg-panel p-3">
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-muted">{name}&apos;s bot</h3>
      {info.bot && m ? (
        info.bot.personal ? (
          <p>Trained on {m.games} of their games. It predicts {pct(m.tuned.top1)} of their moves in games it never saw (the {info.bot.baseModel.replace("base-", "")}-level model: {pct(m.base.top1)}).
            {info.errorRates && <> Observed report error rates: {phaseRates(info.errorRates)}.</>}</p>
        ) : (
          <p>Fine-tuning on {m.games} games did not beat the {info.bot.baseModel.replace("base-", "")}-level model ({pct(m.tuned.top1)} vs {pct(m.base.top1)}), so that model plays for them. More games usually help.</p>
        )
      ) : (
        <p>No personal bot yet. For now, out of their games, a stand-in model of {info.baseModel.replace("base-", "")}-level players answers.</p>
      )}
      {busy ? (
        <div className="mt-2 rounded-md bg-ink px-3 py-2">
          <p className="font-semibold text-mint">
            {info.job!.kind === "bot.fetch" ? `Downloading ${name}'s ${info.bot ? "new " : ""}games to learn from…` : `Learning to play like ${name}…`}
            {info.etaSeconds !== undefined && <span className="font-normal text-soft"> {formatEta(info.etaSeconds)}</span>}
          </p>
          <p className="mt-1 text-xs text-muted">
            {info.job!.status === "queued" ? "Waiting for the trainer. " : ""}It runs in the background; you can keep playing. {info.bot ? "Until it is ready, the current bot keeps playing." : <>Until it is ready, {name}&apos;s real opening moves are played, then the stand-in model.</>}
          </p>
        </div>
      ) : (
        <>
          {info.job?.status === "dead" && info.job.error && <p className="mt-2 text-xs text-loss">Could not train a bot: {info.job.error.replace(/^\w+: /, "")}</p>}
          <button onClick={onTrain} className="mt-2 rounded-full bg-raised px-3 py-1 text-xs font-semibold hover:bg-line">
            {info.bot ? "Retrain on new games" : "Train a bot on their games"}
          </button>
        </>
      )}
    </section>
  );
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

function formatEta(seconds: number): string {
  if (seconds < 60) return "less than a minute left";
  const m = Math.round(seconds / 60);
  return `about ${m} minute${m === 1 ? "" : "s"} left`;
}

const phaseRates = (r: Partial<Record<Phase, number>>) =>
  (["opening", "middlegame", "endgame"] as const).filter((p) => r[p] !== undefined).map((p) => `${pct(r[p]!)} of ${p} moves`).join(", ");

function describeEnd(g: Chess): string {
  if (g.isCheckmate()) return `Checkmate. ${g.turn() === "w" ? "Black" : "White"} wins.`;
  if (g.isStalemate()) return "Stalemate.";
  if (g.isThreefoldRepetition()) return "Draw by repetition.";
  if (g.isInsufficientMaterial()) return "Draw: insufficient material.";
  return "Draw.";
}
