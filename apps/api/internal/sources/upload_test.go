package sources

import (
	"fmt"
	"strings"
	"testing"
)

func TestUploadedTimeControlClassification(t *testing.T) {
	cases := map[string]string{
		"40/7200:3600":       TimeClassical,
		"40/5400+30:1800+30": TimeClassical,
		"40/120+2:3600":      TimeBlitz,
		"40/300+5:1800":      TimeRapid,
		"1/86400":            TimeCorrespondence,
		"":                   TimeClassical,
		"?":                  TimeClassical,
		"-":                  TimeClassical,
	}
	for control, want := range cases {
		t.Run(control, func(t *testing.T) {
			pgn := strings.Replace(samplePGN, "180+2", control, 1)
			games := ParseUploadedPGN(pgn)
			if len(games) != 1 || games[0].TimeClass != want {
				t.Fatalf("want class %q, got %+v", want, games)
			}
		})
	}
}

func TestUploadedPGNGameLimit(t *testing.T) {
	var pgn strings.Builder
	for i := 0; i < 2002; i++ {
		fmt.Fprintf(&pgn, "[White \"player%d\"]\n\n1. e4 e5 *\n\n", i)
	}
	games := ParseUploadedPGN(pgn.String())
	if len(games) != 2000 {
		t.Fatalf("got %d games, want 2000", len(games))
	}
	if games[1999].White.Username != "player1999" {
		t.Fatalf("wrong last game: %+v", games[1999])
	}
}

func TestUploadedPGNStopsReadingAtLimit(t *testing.T) {
	lines := func(yield func(string) bool) {
		for i := 0; i < 2000; i++ {
			if !yield("[Event \"test\"]") || !yield("1. e4 e5 *") {
				return
			}
		}
		// One header of lookahead marks the end of the 2,000th game.
		if !yield("[Event \"overflow\"]") {
			return
		}
		t.Fatal("parser read beyond the game limit")
	}
	if games := parseUploadedPGN(lines); len(games) != 2000 {
		t.Fatalf("got %d games, want 2000", len(games))
	}
}

func TestUploadedPGNSkipsOverlongGames(t *testing.T) {
	for _, plies := range []int{1000, 1001} {
		t.Run(fmt.Sprint(plies), func(t *testing.T) {
			moves := strings.Repeat("Nf3 Nf6 Ng1 Ng8 ", plies/4) + strings.Repeat("Nf3 ", plies%4)
			pgn := "[White \"long\"]\n\n" + moves + "*\n\n" + samplePGN
			games := ParseUploadedPGN(pgn)
			want := 1
			if plies == 1000 {
				want = 2
			}
			if len(games) != want || games[len(games)-1].White.Username != "alice" {
				t.Fatalf("got %d games, want %d including the following normal game", len(games), want)
			}
			if plies == 1000 && len(games[0].SAN) != 1000 {
				t.Fatalf("boundary game has %d plies", len(games[0].SAN))
			}
		})
	}
}
