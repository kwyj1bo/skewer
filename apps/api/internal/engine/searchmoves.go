package engine

import (
	"fmt"
	"sort"

	"github.com/notnil/chess"
)

const MaxSearchMoves = 8

// ValidateSearchMoves returns sorted, unique legal root moves. Empty means unrestricted.
func ValidateSearchMoves(pos *chess.Position, moves []string) ([]string, error) {
	if len(moves) > MaxSearchMoves {
		return nil, fmt.Errorf("searchMoves must contain at most %d moves", MaxSearchMoves)
	}
	if len(moves) == 0 {
		return nil, nil
	}
	legal := make(map[string]bool)
	for _, move := range pos.ValidMoves() {
		legal[chess.UCINotation{}.Encode(pos, move)] = true
	}
	seen := make(map[string]bool, len(moves))
	out := make([]string, 0, len(moves))
	for _, move := range moves {
		if !legal[move] {
			return nil, fmt.Errorf("searchMoves contains an illegal UCI move: %q", move)
		}
		if !seen[move] {
			seen[move] = true
			out = append(out, move)
		}
	}
	sort.Strings(out)
	return out, nil
}
