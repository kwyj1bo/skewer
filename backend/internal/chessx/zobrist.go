// Package chessx holds the chess logic Skewer needs on top of notnil/chess:
// stable position hashing, FEN normalisation, win-probability maths, game
// phases, move replay and opening names.
package chessx

import (
	"github.com/notnil/chess"
)

// Zobrist keys are generated from a fixed seed with splitmix64, so every
// process (API, worker, tests) computes the same hash for the same position.
// The hash ignores the move counters on purpose: two games that reach the
// same pieces, side to move, castling rights and capturable en passant square
// share one row in the positions table.
var (
	pieceKeys    [12][64]uint64
	castleKeys   [4]uint64 // white king, white queen, black king, black queen
	epFileKeys   [8]uint64
	blackToMove  uint64
	zobristReady = initZobrist()
)

func splitmix64(state *uint64) uint64 {
	*state += 0x9E3779B97F4A7C15
	z := *state
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
	z = (z ^ (z >> 27)) * 0x94D049BB133111EB
	return z ^ (z >> 31)
}

func initZobrist() bool {
	state := uint64(0x5EED_C4E5_5ABE_0001)
	for p := 0; p < 12; p++ {
		for sq := 0; sq < 64; sq++ {
			pieceKeys[p][sq] = splitmix64(&state)
		}
	}
	for i := range castleKeys {
		castleKeys[i] = splitmix64(&state)
	}
	for i := range epFileKeys {
		epFileKeys[i] = splitmix64(&state)
	}
	blackToMove = splitmix64(&state)
	return true
}

func pieceIndex(p chess.Piece) int {
	// notnil piece types: King=1 .. Pawn=6. White pieces 0-5, black 6-11.
	idx := int(p.Type()) - 1
	if p.Color() == chess.Black {
		idx += 6
	}
	return idx
}

// Hash returns the 64-bit Zobrist hash of a position.
func Hash(pos *chess.Position) uint64 {
	_ = zobristReady
	var h uint64
	board := pos.Board()
	for sq, piece := range board.SquareMap() {
		if piece == chess.NoPiece {
			continue
		}
		h ^= pieceKeys[pieceIndex(piece)][int(sq)]
	}
	cr := pos.CastleRights()
	if cr.CanCastle(chess.White, chess.KingSide) {
		h ^= castleKeys[0]
	}
	if cr.CanCastle(chess.White, chess.QueenSide) {
		h ^= castleKeys[1]
	}
	if cr.CanCastle(chess.Black, chess.KingSide) {
		h ^= castleKeys[2]
	}
	if cr.CanCastle(chess.Black, chess.QueenSide) {
		h ^= castleKeys[3]
	}
	if ep := capturableEnPassant(pos); ep != chess.NoSquare {
		h ^= epFileKeys[int(ep.File())]
	}
	if pos.Turn() == chess.Black {
		h ^= blackToMove
	}
	return h
}

// HashKey is the hash as a signed int64, the form stored in Postgres BIGINT.
func HashKey(pos *chess.Position) int64 { return int64(Hash(pos)) }

// capturableEnPassant returns the en passant square only when a pawn of the
// side to move stands next to it and could capture. FEN writes the square
// after every double push; counting it then would split identical positions.
func capturableEnPassant(pos *chess.Position) chess.Square {
	ep := pos.EnPassantSquare()
	if ep == chess.NoSquare {
		return chess.NoSquare
	}
	board := pos.Board()
	mover := pos.Turn()
	// The capturing pawn sits on the rank the double-pushed pawn landed on.
	pawnRank := int(ep.Rank()) - 1
	if mover == chess.Black {
		pawnRank = int(ep.Rank()) + 1
	}
	for _, df := range []int{-1, 1} {
		f := int(ep.File()) + df
		if f < 0 || f > 7 || pawnRank < 0 || pawnRank > 7 {
			continue
		}
		sq := chess.Square(pawnRank*8 + f)
		p := board.Piece(sq)
		if p.Type() == chess.Pawn && p.Color() == mover {
			return ep
		}
	}
	return chess.NoSquare
}
