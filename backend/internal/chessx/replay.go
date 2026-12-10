package chessx

import (
	"fmt"
	"strings"

	"github.com/notnil/chess"
)

// Ply is one half-move of a replayed game.
type Ply struct {
	Index      int    // 1-based ply number
	FENBefore  string // normalised FEN (4 fields) of the position before the move
	HashBefore int64
	FENAfter   string
	HashAfter  int64
	UCI        string
	SAN        string
	WhiteMoved bool
	Phase      Phase // phase of the position before the move
}

// NormalizeFEN drops the halfmove and fullmove counters so equal positions
// get equal strings.
func NormalizeFEN(fen string) string {
	f := strings.Fields(fen)
	if len(f) >= 4 {
		return strings.Join(f[:4], " ")
	}
	return fen
}

// FullFEN adds zero counters back so engines and chess libraries accept it.
func FullFEN(norm string) string {
	if len(strings.Fields(norm)) == 4 {
		return norm + " 0 1"
	}
	return norm
}

// ParseFEN validates a FEN (full or normalised) and returns the position.
func ParseFEN(fen string) (*chess.Position, error) {
	opt, err := chess.FEN(FullFEN(strings.TrimSpace(fen)))
	if err != nil {
		return nil, fmt.Errorf("invalid FEN: %w", err)
	}
	g := chess.NewGame(opt)
	return g.Position(), nil
}

// ReplaySAN replays a game given as SAN moves from the starting position.
func ReplaySAN(sans []string) ([]Ply, error) {
	return replay(chess.StartingPosition(), sans, chess.AlgebraicNotation{})
}

// ReplayUCI replays UCI moves from the given position (nil = start).
func ReplayUCI(start *chess.Position, ucis []string) ([]Ply, error) {
	if start == nil {
		start = chess.StartingPosition()
	}
	return replay(start, ucis, chess.UCINotation{})
}

func replay(pos *chess.Position, moves []string, dec chess.Notation) ([]Ply, error) {
	plies := make([]Ply, 0, len(moves))
	san := chess.AlgebraicNotation{}
	uci := chess.UCINotation{}
	for i, m := range moves {
		mv, err := decodeLegal(pos, m, dec)
		if err != nil {
			return plies, fmt.Errorf("ply %d %q: %w", i+1, m, err)
		}
		next := pos.Update(mv)
		plies = append(plies, Ply{
			Index:      i + 1,
			FENBefore:  NormalizeFEN(pos.String()),
			HashBefore: HashKey(pos),
			FENAfter:   NormalizeFEN(next.String()),
			HashAfter:  HashKey(next),
			UCI:        uci.Encode(pos, mv),
			SAN:        san.Encode(pos, mv),
			WhiteMoved: pos.Turn() == chess.White,
			Phase:      PhaseOf(pos, i+1),
		})
		pos = next
	}
	return plies, nil
}

// decodeLegal decodes a move and checks it is legal. notnil's UCI decoder
// accepts any from/to pair, so legality is checked against ValidMoves.
func decodeLegal(pos *chess.Position, m string, dec chess.Notation) (*chess.Move, error) {
	mv, err := dec.Decode(pos, m)
	if err != nil {
		return nil, err
	}
	for _, v := range pos.ValidMoves() {
		if v.S1() == mv.S1() && v.S2() == mv.S2() && v.Promo() == mv.Promo() {
			return v, nil
		}
	}
	return nil, fmt.Errorf("illegal move")
}

// UCIToSAN converts one UCI move in a position to SAN.
func UCIToSAN(pos *chess.Position, u string) (string, error) {
	mv, err := decodeLegal(pos, u, chess.UCINotation{})
	if err != nil {
		return "", err
	}
	return chess.AlgebraicNotation{}.Encode(pos, mv), nil
}

// IsLegalUCI reports whether a UCI move is legal in the position.
func IsLegalUCI(pos *chess.Position, u string) bool {
	_, err := decodeLegal(pos, u, chess.UCINotation{})
	return err == nil
}
