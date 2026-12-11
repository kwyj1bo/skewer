"use client";

import { Chess } from "chess.js";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chessboard, type Arrow } from "react-chessboard";
import { api } from "@/lib/api";
import AssistantPanel from "@/components/assistant/assistant-panel";
import { formatEval, fullFen, playUci, sampleBook, sideToMove, whiteShare } from "@/lib/chess";
import { predict, sample, type Prediction } from "@/lib/bot/model";
import type { BotInfo, BookMove, EngineLine } from "@/lib/types";

export type Opponent = {
  playerId: number;
  username: string;
  /** The colour the scouted player has on this board. */
  color: "white" | "black";
  timeClass?: string;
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
 * they answer with a move they actually played in that position (weighted
 * by how often). Once you leave their games, their bot answers: a neural
 * network trained to predict their moves (or, until one is trained, a
 * network for players of their rating). The engine is only a last resort.
 */
export default function PlayBoard({ initialFen, orientation = "white", opponent, hintArrows, startInPlayMode, assistant }: Props) {
  const start = fullFen(initialFen);
  const [line, setLine] = useState<Node[]>([{ fen: start }]);
  const [cursor, setCursor] = useState(0);
  const [mode, setMode] = useState<"analyse" | "play">(startInPlayMode && opponent ? "play" : "analyse");
  const [showEngine, setShowEngine] = useState(true);
  const [engine, setEngine] = useState<{ fen: string; lines: EngineLine[] } | null>(null);
  const [book, setBook] = useState<{ fen: string; moves: BookMove[]; total: number } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [status, setStatus] = useState<string>("");
  const [thinking, setThinking] = useState(false);
  const [botInfo, setBotInfo] = useState<BotInfo | null>(null);
  const [band, setBand] = useState<(typeof BANDS)[number]>("1500");
  const [human, setHuman] = useState<{ fen: string; url: string; pred: Prediction } | null>(null);
  const [showHuman, setShowHuman] = useState(true);

  // Which network plays for the opponent (or for "a player of this rating").
  const modelUrl = opponent ? (botInfo ? botInfo.modelUrl ?? `/models/${botInfo.baseModel}.onnx` : null) : `/models/base-${band}.onnx`;
  const temperature = botInfo?.bot?.temperature ?? 1;
  const modelLabel = opponent
    ? botInfo?.bot?.personal ? `${opponent.username}'s bot` : `a ${botInfo?.baseModel.replace("base-", "")}-level model`
    : `a ${band}-level player`;

  const fen = line[cursor].fen;
  const game = useMemo(() => new Chess(fen), [fen]);
  const turn = sideToMove(fen);
  const atEnd = cursor === line.length - 1;
  const gameOver = game.isGameOver();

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
    api.book(opponent.playerId, fen, opponent.timeClass)
      .then((r) => live && setBook({ fen, moves: r.moves, total: r.total }))
      .catch(() => live && setBook({ fen, moves: [], total: 0 }));
    return () => { live = false; };
  }, [fen, opponent]);

  // Bot / model info for the opponent; refreshes while training runs.
  useEffect(() => {
    if (!opponent) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = () => api.bot(opponent.playerId, opponent.timeClass).then((b) => {
      if (!live) return;
      setBotInfo(b);
      if (b.job && (b.job.status === "queued" || b.job.status === "running")) timer = setTimeout(load, 5000);
    }).catch(() => {});
    void load();
    return () => { live = false; clearTimeout(timer); };
  }, [opponent]);

  // The human-like view: what this kind of player would play here, and how often they win from here.
  useEffect(() => {
    if (!showHuman || gameOver || !modelUrl) return;
    let live = true;
    predict(modelUrl, game).then((pred) => live && setHuman({ fen, url: modelUrl, pred })).catch(() => {});
    return () => { live = false; };
  }, [fen, game, gameOver, modelUrl, showHuman]);

  // In play mode, answer for the opponent when it is their move.
  const replying = useRef(false);
  useEffect(() => {
    if (mode !== "play" || !opponent || !atEnd || gameOver || turn !== opponent.color) return;
    if (!book || book.fen !== fen || replying.current) return;
    replying.current = true;
    setThinking(true);
    const go = async () => {
      try {
        const pick = sampleBook(book.moves);
        if (pick) {
          await new Promise((r) => setTimeout(r, 350));
          push(pick.uci, "book");
          setStatus(`${opponent.username} played ${pick.san} here in ${pick.count} of ${book.total} games.`);
          return;
        }
        if (modelUrl) {
          try {
            const pred = await predict(modelUrl, game);
            const pickBot = sample(pred.moves, temperature, 8);
            await new Promise((r) => setTimeout(r, 250));
            push(uciOf(pickBot.move), "bot");
            setStatus(`Out of ${opponent.username}'s games: ${modelLabel} played ${pickBot.move.san} (${Math.round(pickBot.p * 100)}% likely).`);
            return;
          } catch {
            // fall through to the engine
          }
        }
        const r = await api.analyse(fen, 1, 400);
        if (r.lines[0]) {
          push(r.lines[0].move, "engine");
          setStatus(`Out of ${opponent.username}'s games: the engine answered ${r.lines[0].san} (the bot model could not load).`);
        }
      } catch {
        setStatus("Could not get a reply. Try again.");
      } finally {
        replying.current = false;
        setThinking(false);
      }
    };
    void go();
  }, [mode, opponent, atEnd, gameOver, turn, book, fen, push, modelUrl, game, temperature, modelLabel]);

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
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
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

  return (
    <div className="flex flex-col gap-5 xl:flex-row">
      <div className="flex gap-2">
        {showEngine && (
          <div className="relative w-3 overflow-hidden rounded bg-[#20302f]" title="Engine evaluation">
            <div className="absolute bottom-0 w-full bg-[#eef2f1] transition-all duration-500"
              style={{ height: `${(orientation === "white" ? share : 1 - share) * 100}%` }} />
          </div>
        )}
        <div className="w-[min(92vw,560px)]">
          <Chessboard options={{
            id: "skewer-board",
            position: fen,
            boardOrientation: orientation,
            arrows,
            squareStyles,
            allowDrawingArrows: true,
            darkSquareStyle: { backgroundColor: "#4b7d6f" },
            lightSquareStyle: { backgroundColor: "#dfe8df" },
            canDragPiece: ({ piece }) => canMove(piece.pieceType[0] === "w" ? "white" : "black"),
            onPieceDrop: ({ sourceSquare, targetSquare }) => !!targetSquare && tryMove(sourceSquare, targetSquare),
            onSquareClick: ({ square, piece }) => {
              if (selected && selected !== square && tryMove(selected, square)) return;
              setSelected(piece && canMove(piece.pieceType[0] === "w" ? "white" : "black") ? square : null);
            },
          }} />
        </div>
      </div>

      <aside className="flex w-full max-w-[420px] flex-col gap-4 text-sm text-[#cfe0dc]">
        <div className="flex flex-wrap gap-2">
          <ModeButton active={mode === "analyse"} onClick={() => setMode("analyse")}>Analyse</ModeButton>
          {opponent && (
            <ModeButton active={mode === "play"} onClick={() => { setMode("play"); setStatus(`You have ${opponent.color === "white" ? "black" : "white"}. ${opponent.username} replies from their own games.`); }}>
              Play vs {opponent.username}
            </ModeButton>
          )}
          <ModeButton active={showEngine} onClick={() => setShowEngine((v) => !v)}>Engine {showEngine ? "on" : "off"}</ModeButton>
          <ModeButton active={showHuman} onClick={() => setShowHuman((v) => !v)}>Human view {showHuman ? "on" : "off"}</ModeButton>
          <ModeButton onClick={() => { setLine([{ fen: start }]); setCursor(0); setStatus(""); }}>Reset</ModeButton>
        </div>

        {status && <p className="rounded-md bg-[#20302f] px-3 py-2 text-[#e9f3f0]">{status}</p>}
        {gameOver && <p className="font-semibold text-[#1dd5a0]">{describeEnd(game)}</p>}
        {thinking && <p className="text-[#8fb3aa]">{opponent?.username} is thinking…</p>}

        {showEngine && (
          <section>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">Engine</h3>
            {lines.length === 0 && !gameOver && <p className="text-[#8fb3aa]">Analysing…</p>}
            <ul className="space-y-1">
              {lines.map((l, i) => (
                <li key={`${i}-${l.move}`} className="flex gap-2">
                  <span className="w-14 shrink-0 font-semibold text-[#eef2f1]">{formatEval(l.cp, l.mate)}</span>
                  <button className="truncate text-left hover:text-[#1dd5a0]" onClick={() => mode === "analyse" && push(l.move, "you")}
                    title={mode === "analyse" ? "Play this move" : undefined}>
                    {(l.pvSan ?? [l.san]).slice(0, 8).join(" ")}
                  </button>
                </li>
              ))}
            </ul>
            {top && <p className="mt-1 text-xs text-[#6f918a]">Depth {top.depth}</p>}
          </section>
        )}

        {showHuman && (
          <section>
            <h3 className="mb-1 flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">
              <span>Human view: {modelLabel}</span>
              {!opponent && (
                <span className="flex gap-1 normal-case">
                  {BANDS.map((b) => (
                    <button key={b} onClick={() => setBand(b)} className={`rounded px-1.5 ${band === b ? "bg-[#1dd5a0] text-[#07272e]" : "bg-[#20302f]"}`}>{b}</button>
                  ))}
                </span>
              )}
            </h3>
            {humanPred ? (
              <>
                <WDLBar wdl={humanPred.wdl} turn={turn} />
                <ul className="mt-2 space-y-0.5">
                  {humanPred.moves.slice(0, 4).map((m) => (
                    <li key={uciOf(m.move)} className="flex items-center gap-2">
                      <button className="w-14 text-left font-semibold text-[#eef2f1] hover:text-[#1dd5a0]" onClick={() => mode === "analyse" && push(uciOf(m.move), "you")}>{m.move.san}</button>
                      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#20302f]"><span className="block h-full bg-[#8fb3aa]" style={{ width: `${m.p * 100}%` }} /></span>
                      <span className="w-10 text-right text-xs">{Math.round(m.p * 100)}%</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-1 text-xs text-[#6f918a]">Moves this kind of player tends to choose, and how games from here usually end for the side to move. Not the engine&apos;s opinion.</p>
              </>
            ) : !gameOver && <p className="text-[#8fb3aa]">Loading model…</p>}
          </section>
        )}

        {opponent && <BotPanel info={botInfo} name={opponent.username} onTrain={() => api.trainBot(opponent.playerId, opponent.timeClass).then(() => api.bot(opponent.playerId, opponent.timeClass)).then(setBotInfo).catch(() => {})} />}
        {assistant && <AssistantPanel fen={fen} scoutId={assistant.scoutId} rating={assistant.rating} opponent={opponent} />}

        {opponent && (
          <section>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">
              {opponent.username}&apos;s choices here
            </h3>
            {turn !== opponent.color ? (
              <p className="text-[#8fb3aa]">Your move. Their replies from real games show up after it.</p>
            ) : bookMoves.length === 0 ? (
              <p className="text-[#8fb3aa]">They never reached this position in the scouted games.</p>
            ) : (
              <table className="w-full">
                <tbody>
                  {bookMoves.slice(0, 6).map((m) => (
                    <tr key={m.uci} className="border-b border-[#2a3c3b]">
                      <td className="py-1 font-semibold text-[#eef2f1]">
                        <button disabled={mode === "play"} onClick={() => push(m.uci, "book")} className="hover:text-[#1dd5a0] disabled:hover:text-inherit">{m.san}</button>
                      </td>
                      <td className="py-1 text-right">{m.count} {m.count === 1 ? "game" : "games"}</td>
                      <td className="py-1 text-right">{Math.round(m.score * 100)}% score</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        )}

        <section>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">Moves</h3>
          <div className="flex flex-wrap gap-x-2 gap-y-1">
            {line.slice(1).map((n, i) => (
              <button key={i} onClick={() => setCursor(i + 1)}
                className={`rounded px-1 ${cursor === i + 1 ? "bg-[#1dd5a0] text-[#07272e]" : "hover:bg-[#20302f]"} ${n.by === "book" ? "underline decoration-[#1dd5a0]/60" : ""}`}>
                {n.san}
              </button>
            ))}
            {line.length === 1 && <span className="text-[#6f918a]">Move a piece to start. ← and → step through the line.</span>}
          </div>
          <p className="mt-2 text-xs text-[#6f918a]">Underlined moves came from the opponent&apos;s real games.</p>
        </section>
      </aside>
    </div>
  );
}

function ModeButton({ active, onClick, children }: { active?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick}
      className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${active ? "bg-[#1dd5a0] text-[#07272e]" : "bg-[#20302f] text-[#cfe0dc] hover:bg-[#2a3c3b]"}`}>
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
        <span className="bg-[#1dd5a0]" style={{ width: `${win * 100}%` }} />
        <span className="bg-[#8fb3aa]" style={{ width: `${draw * 100}%` }} />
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
    <section className="rounded-lg bg-[#1d2d2e] p-3">
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-[#8fb3aa]">{name}&apos;s bot</h3>
      {info.bot && m ? (
        info.bot.personal ? (
          <p>Trained on {m.games} of their games. It predicts {pct(m.tuned.top1)} of their moves in games it never saw (the {info.bot.baseModel.replace("base-", "")}-level model: {pct(m.base.top1)}).</p>
        ) : (
          <p>Fine-tuning on {m.games} games did not beat the {info.bot.baseModel.replace("base-", "")}-level model ({pct(m.tuned.top1)} vs {pct(m.base.top1)}), so that model plays for them. More games usually help.</p>
        )
      ) : (
        <p>No personal bot yet. Out of their games, a model of {info.baseModel.replace("base-", "")}-level players answers.</p>
      )}
      {busy ? (
        <p className="mt-2 text-[#1dd5a0]">Training a bot on their games… ({info.job!.status})</p>
      ) : (
        <>
          {info.job?.status === "dead" && info.job.error && <p className="mt-2 text-xs text-[#ffb4b4]">Last training failed: {info.job.error.replace(/^\w+: /, "")}</p>}
          <button onClick={onTrain} className="mt-2 rounded-full bg-[#20302f] px-3 py-1 text-xs font-semibold hover:bg-[#2a3c3b]">
            {info.bot ? "Retrain on new games" : "Train a bot on their games"}
          </button>
        </>
      )}
    </section>
  );
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

function describeEnd(g: Chess): string {
  if (g.isCheckmate()) return `Checkmate. ${g.turn() === "w" ? "Black" : "White"} wins.`;
  if (g.isStalemate()) return "Stalemate.";
  if (g.isThreefoldRepetition()) return "Draw by repetition.";
  if (g.isInsufficientMaterial()) return "Draw: insufficient material.";
  return "Draw.";
}
