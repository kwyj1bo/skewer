package chessx

import "github.com/notnil/chess"

// Phase is the stage of the game a position belongs to.
type Phase string

const (
	PhaseOpening    Phase = "opening"
	PhaseMiddlegame Phase = "middlegame"
	PhaseEndgame    Phase = "endgame"
)

// NonPawnMaterial sums minor and major pieces for both sides
// (N=3, B=3, R=5, Q=9). The start position has 62.
func NonPawnMaterial(pos *chess.Position) int {
	total := 0
	for _, p := range pos.Board().SquareMap() {
		switch p.Type() {
		case chess.Knight, chess.Bishop:
			total += 3
		case chess.Rook:
			total += 5
		case chess.Queen:
			total += 9
		}
	}
	return total
}

// PhaseOf classifies a position by material first, then by move number.
// Endgame: at most 26 points of non-pawn material left (for example two rooks
// and a minor piece each). Opening: the first 20 plies while almost all
// pieces are still on the board.
func PhaseOf(pos *chess.Position, ply int) Phase {
	m := NonPawnMaterial(pos)
	switch {
	case m <= 26:
		return PhaseEndgame
	case ply <= 20 && m >= 52:
		return PhaseOpening
	default:
		return PhaseMiddlegame
	}
}
