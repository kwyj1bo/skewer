package sources

import (
	"fmt"
	"testing"
)

func TestChessComTerminationFallback(t *testing.T) {
	cases := map[string]string{
		"checkmated":         "checkmate",
		"timeout":            "timeout",
		"resigned":           "resignation",
		"agreed":             "draw by agreement",
		"repetition":         "draw by repetition",
		"stalemate":          "stalemate",
		"insufficient":       "insufficient material",
		"timevsinsufficient": "draw",
		"abandoned":          "abandoned",
		"50move":             "drawn by 50-move rule",
	}
	for result, want := range cases {
		for _, term := range []string{"", "Normal", "?", "Unknown", "Unterminated"} {
			for _, white := range []bool{true, false} {
				t.Run(fmt.Sprintf("%s/%s/white=%t", result, term, white), func(t *testing.T) {
					g := chessComGame{
						Rules: "chess",
						PGN:   fmt.Sprintf("[Termination %q]\n\n1. e4 e5 *", term),
						White: chessComSide{Result: "win"},
						Black: chessComSide{Result: result},
					}
					if white {
						g.White, g.Black = g.Black, g.White
					}
					got, ok := g.toGame()
					if !ok || got.Termination != want {
						t.Fatalf("termination: got %q (ok=%v), want %q", got.Termination, ok, want)
					}
				})
			}
		}
	}
}

func TestChessComTerminationPreservesHelpfulText(t *testing.T) {
	for _, term := range []string{"bob won by checkmate", "Time forfeit", "Abandoned", "Rules infraction"} {
		g := chessComGame{
			Rules: "chess",
			PGN:   fmt.Sprintf("[Termination %q]\n\n1. e4 e5 *", term),
			White: chessComSide{Result: "resigned"},
			Black: chessComSide{Result: "win"},
		}
		got, ok := g.toGame()
		if !ok || got.Termination != term {
			t.Fatalf("termination: got %q (ok=%v), want %q", got.Termination, ok, term)
		}
	}
}

func TestChessComTerminationWithoutUsefulResults(t *testing.T) {
	for _, result := range []string{"", "win", "new-code"} {
		g := chessComGame{
			Rules: "chess",
			PGN:   "[Termination \"Normal\"]\n\n1. e4 e5 *",
			White: chessComSide{Result: result},
			Black: chessComSide{Result: "win"},
		}
		got, ok := g.toGame()
		if !ok || got.Termination != "Normal" {
			t.Fatalf("termination: got %q (ok=%v), want original text", got.Termination, ok)
		}
	}
}
