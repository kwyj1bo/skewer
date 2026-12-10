"use client";

import { Chess } from "chess.js";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chessboard, type Arrow } from "react-chessboard";
import { api } from "@/lib/api";
import { formatEval, fullFen, playUci, sampleBook, sideToMove, whiteShare } from "@/lib/chess";
import type { BookMove, EngineLine } from "@/lib/types";

export type Opponent = {
  playerId: number;
  username: string;
  /** The colour the scouted player has on this board. */
  color: "white" | "black";
  timeClass?: string;
};

type Node = { fen: string; san?: string; uci?: string; by?: "you" | "book" | "engine" };

type Props = {
  initialFen: string;
  orientation?: "white" | "black";
  opponent?: Opponent;
  /** Arrows for the first position, e.g. the move played (red) and the better move (green). */
  hintArrows?: Arrow[];
  startInPlayMode?: boolean;
};

const GREEN = "rgba(29, 213, 160, 0.85)";

/**
 * An interactive board. "Analyse" mode lets you move both sides with the
 * engine running. "Play" mode lets you play against the scouted opponent:
 * they answer with a move they actually played in that position (weighted
 * by how often), and the engine fills in once you leave their games.
 */
export default function PlayBoard({ initialFen, orientation = "white", opponent, hintArrows, startInPlayMode }: Props) {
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
        const r = await api.analyse(fen, 1, 400);
        if (r.lines[0]) {
          push(r.lines[0].move, "engine");
          setStatus(`Out of ${opponent.username}'s games: the engine answered ${r.lines[0].san}.`);
        }
      } catch {
        setStatus("Could not get a reply. Try again.");
      } finally {
        replying.current = false;
        setThinking(false);
      }
    };
    void go();
  }, [mode, opponent, atEnd, gameOver, turn, book, fen, push]);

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
              {lines.map((l) => (
                <li key={l.move} className="flex gap-2">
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

function describeEnd(g: Chess): string {
  if (g.isCheckmate()) return `Checkmate. ${g.turn() === "w" ? "Black" : "White"} wins.`;
  if (g.isStalemate()) return "Stalemate.";
  if (g.isThreefoldRepetition()) return "Draw by repetition.";
  if (g.isInsufficientMaterial()) return "Draw: insufficient material.";
  return "Draw.";
}
