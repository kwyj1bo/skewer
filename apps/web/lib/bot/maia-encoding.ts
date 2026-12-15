// Matches the pinned upstream Maia-3 UCI encoder, including per-board perspective.
import { Chess, type Move } from "chess.js";

const PIECES = ["p", "n", "b", "r", "q", "k"];
export const MAIA_MOVES = 4352;
export const MAIA_TOKEN_SIZE = 97;

export function encodeMaiaHistory(game: Chess): Float32Array {
  const history = game.history({ verbose: true });
  const fens = [...history.slice(-7).map((move) => move.before), game.fen()];
  while (fens.length < 8) fens.unshift(fens[0]);
  const result = new Float32Array(64 * MAIA_TOKEN_SIZE);
  fens.forEach((fen, step) => {
    const board = new Chess(fen);
    for (const row of board.board()) for (const piece of row) {
      if (!piece) continue;
      let square = squareIndex(piece.square);
      if (board.turn() === "b") square ^= 56;
      const channel = PIECES.indexOf(piece.type) + (piece.color === board.turn() ? 0 : 6);
      result[square * MAIA_TOKEN_SIZE + step * 12 + channel] = 1;
    }
  });
  return result;
}

export function maiaLegalMoves(game: Chess): Map<number, Move> {
  const moves = new Map<number, Move>();
  for (const move of game.moves({ verbose: true })) {
    let from = squareIndex(move.from), to = squareIndex(move.to);
    if (game.turn() === "b") { from ^= 56; to ^= 56; }
    const index = move.promotion
      ? 4096 + ((from % 8) * 8 + to % 8) * 4 + ["q", "r", "b", "n"].indexOf(move.promotion)
      : from * 64 + to;
    moves.set(index, move);
  }
  return moves;
}

function squareIndex(square: string): number {
  return (square.charCodeAt(1) - 49) * 8 + square.charCodeAt(0) - 97;
}
