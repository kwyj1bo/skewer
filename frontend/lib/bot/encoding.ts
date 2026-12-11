// Board encoding for the in-browser models. Mirrors ml/skewer_ml/encoding.py
// exactly (checked against ml/tests/fixtures/encoding.json):
//   17 planes x 64 squares, seen from the side to move (Black's view is
//   mirrored vertically), planes 0-5 my P N B R Q K, 6-11 theirs,
//   12-15 castling (mine K/Q, theirs K/Q), 16 en passant square when a
//   capture is possible. Moves: from * 64 + to in the same frame, queen
//   promotions only.
import { Chess, type Move } from "chess.js";

export const N_PLANES = 17;
export const N_MOVES = 4096;
const ORDER = ["p", "n", "b", "r", "q", "k"] as const;

const squareIndex = (sq: string) => (sq.charCodeAt(1) - 49) * 8 + (sq.charCodeAt(0) - 97);
const mirror = (i: number) => i ^ 56;

export function encodePlanes(game: Chess): Float32Array {
  const planes = new Float32Array(N_PLANES * 64);
  const me = game.turn();
  const flip = me === "b";
  const board = game.board();
  for (const row of board) {
    for (const p of row) {
      if (!p) continue;
      let sq = squareIndex(p.square);
      if (flip) sq = mirror(sq);
      const plane = ORDER.indexOf(p.type as (typeof ORDER)[number]) + (p.color === me ? 0 : 6);
      planes[plane * 64 + sq] = 1;
    }
  }
  const them = me === "w" ? "b" : "w";
  const mine = game.getCastlingRights(me);
  const theirs = game.getCastlingRights(them);
  const rights = [mine.k, mine.q, theirs.k, theirs.q];
  rights.forEach((on, i) => {
    if (on) planes.fill(1, (12 + i) * 64, (13 + i) * 64);
  });
  const ep = game.moves({ verbose: true }).find((m) => m.isEnPassant());
  if (ep) {
    let sq = squareIndex(ep.to);
    if (flip) sq = mirror(sq);
    planes[16 * 64 + sq] = 1;
  }
  return planes;
}

export function moveIndex(m: Pick<Move, "from" | "to">, turn: "w" | "b"): number {
  let f = squareIndex(m.from);
  let t = squareIndex(m.to);
  if (turn === "b") {
    f = mirror(f);
    t = mirror(t);
  }
  return f * 64 + t;
}

/** Legal moves the model can express (queen promotions only), keyed by policy index. */
export function legalMoves(game: Chess): Map<number, Move> {
  const out = new Map<number, Move>();
  for (const m of game.moves({ verbose: true })) {
    if (m.promotion && m.promotion !== "q") continue;
    out.set(moveIndex(m, game.turn()), m);
  }
  return out;
}
