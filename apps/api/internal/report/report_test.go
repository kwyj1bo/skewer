package report

import (
	"math"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func makeGame(t *testing.T, id int64, whiteID, blackID int64, result string, sans []string, clocks []int) store.Game {
	t.Helper()
	plies, err := chessx.ReplaySAN(sans)
	if err != nil {
		t.Fatal(err)
	}
	g := store.Game{ID: id, URL: "https://example.org/g", WhiteID: whiteID, BlackID: blackID, Result: result,
		TimeClass: "blitz", TimeControl: "180+0", PlayedAt: time.Unix(1_700_000_000+id, 0), WhiteRating: 1500, BlackRating: 1500,
		Termination: "resign"}
	g.Opening = chessx.ClassifyOpening(plies).Name
	for i, p := range plies {
		m := store.Move{Ply: p.Index, HashBefore: p.HashBefore, HashAfter: p.HashAfter, UCI: p.UCI, SAN: p.SAN, WhiteMoved: p.WhiteMoved, MoverID: whiteID, Phase: string(p.Phase)}
		if !p.WhiteMoved {
			m.MoverID = blackID
		}
		if i < len(clocks) {
			c := clocks[i]
			m.ClockCS = &c
		}
		g.Moves = append(g.Moves, m)
	}
	return g
}

func TestBuildFindsBlunderAndOpenings(t *testing.T) {
	const me, opp = 1, 2
	sans := []string{"e4", "e5", "Nf3", "Nc6", "Bc4", "Nd4", "Nxe5", "Qg5"}
	g1 := makeGame(t, 10, me, opp, "0-1", sans, nil)
	g2 := makeGame(t, 11, opp, me, "0-1", []string{"d4", "d5", "c4", "e6"}, nil)

	evals := map[int64]chessx.Eval{}
	for _, m := range g1.Moves {
		evals[m.HashBefore] = chessx.Eval{CP: 30}
		evals[m.HashAfter] = chessx.Eval{CP: 30}
	}
	// 4.Nxe5?? hangs: from +30 before to -500 after White's 7th ply.
	bad := g1.Moves[6]
	evals[bad.HashAfter] = chessx.Eval{CP: -500}
	evals[g1.Moves[7].HashAfter] = chessx.Eval{CP: -600}
	best := map[int64]string{bad.HashBefore: "e1g1"}
	fens := map[int64]string{}
	plies, _ := chessx.ReplaySAN(sans)
	for _, p := range plies {
		fens[p.HashBefore] = p.FENBefore
	}

	res := Build(Input{Player: store.Player{ID: me, Username: "me"}, TimeClass: "blitz", Games: []store.Game{g1, g2},
		Evals: evals, BestMoves: best, FENs: fens, Now: time.Unix(0, 0)})
	r := res.Report
	if r.GamesAnalysed != 2 || r.Overall.Wins != 1 || r.Overall.Losses != 1 {
		t.Fatalf("record wrong: %+v", r.Overall)
	}
	if len(r.Mistakes) != 1 || r.Mistakes[0].Played != "Nxe5" || r.Mistakes[0].Judgement != "blunder" {
		t.Fatalf("expected one blunder Nxe5, got %+v", r.Mistakes)
	}
	if r.Mistakes[0].Best != "O-O" || r.Mistakes[0].MoveNumber != "4." || r.Mistakes[0].EvalAfter != -500 {
		t.Fatalf("mistake details wrong: %+v", r.Mistakes[0])
	}
	if len(res.Mistakes) != 1 || res.Mistakes[0].MoverID != me {
		t.Fatalf("stored mistakes wrong: %+v", res.Mistakes)
	}
	if len(r.OpeningsWhite) != 1 || len(r.OpeningsBlack) != 1 || r.OpeningsBlack[0].Family != "Queen's Gambit Declined" {
		t.Fatalf("openings wrong: white %+v black %+v", r.OpeningsWhite, r.OpeningsBlack)
	}
	if r.Repertoire.FirstMoveAsWhite[0].Move != "e4" || r.Repertoire.RepliesAsBlack["d4"][0].Move != "d5" {
		t.Fatalf("repertoire wrong: %+v", r.Repertoire)
	}
	if r.Phases[0].Phase != "opening" || r.Phases[0].Blunders != 1 {
		t.Fatalf("phase stats wrong: %+v", r.Phases[0])
	}
}

func TestClockPressure(t *testing.T) {
	const me, opp = 1, 2
	sans := []string{"e4", "e5", "Nf3", "Nc6"}
	// My clock: 170 s after move 1, then 20 s after move 2 (so move 2 was
	// made with 170 s and is not under pressure; nothing after).
	g := makeGame(t, 1, me, opp, "1-0", sans, []int{17000, 17000, 2000, 16000})
	evals := map[int64]chessx.Eval{}
	for _, m := range g.Moves {
		evals[m.HashBefore] = chessx.Eval{}
		evals[m.HashAfter] = chessx.Eval{}
	}
	r := Build(Input{Player: store.Player{ID: me}, Games: []store.Game{g}, Evals: evals}).Report
	if r.Clock.MovesWithClock != 2 || r.Clock.MovesUnderPressure != 0 {
		t.Fatalf("clock stats wrong: %+v", r.Clock)
	}
}

func TestWilson(t *testing.T) {
	lo, hi := Wilson(0.5, 100)
	if math.Abs(lo-0.404) > 0.01 || math.Abs(hi-0.596) > 0.01 {
		t.Fatalf("wilson(0.5,100) = %f,%f", lo, hi)
	}
	lo, hi = Wilson(0, 3)
	if lo != 0 || hi < 0.5 {
		t.Fatalf("3 losses should leave a wide interval, got %f,%f", lo, hi)
	}
}

func TestEndingKind(t *testing.T) {
	cases := map[string]string{"mate": "checkmate", "outoftime": "time", "bob won on time": "time", "resign": "resignation",
		"Game drawn by repetition": "draw", "stalemate": "draw", "bob won - game abandoned": "abandoned", "bob won by checkmate": "checkmate"}
	for in, want := range cases {
		if got := EndingKind(in); got != want {
			t.Errorf("%q: got %s want %s", in, got, want)
		}
	}
}

func TestBuildCountsCoverage(t *testing.T) {
	const me, opp = 1, 2
	g := makeGame(t, 20, me, opp, "1-0", []string{"e4", "e5", "Nf3", "Nc6"}, nil)
	evals := map[int64]chessx.Eval{}
	// Only the first of my two moves has scores on both sides.
	evals[g.Moves[0].HashBefore] = chessx.Eval{CP: 20}
	evals[g.Moves[0].HashAfter] = chessx.Eval{CP: 25}
	r := Build(Input{Player: store.Player{ID: me}, Games: []store.Game{g}, Evals: evals, Now: time.Unix(0, 0)}).Report
	if r.PlayerMoves != 2 || r.ScoredMoves != 1 {
		t.Fatalf("coverage = %d of %d, want 1 of 2", r.ScoredMoves, r.PlayerMoves)
	}
}

func TestPhaseInsightNeedsSampleAndGap(t *testing.T) {
	mk := func(mid, end int, midRate, endRate float64) []*PhaseStats {
		return []*PhaseStats{
			{Phase: "opening", Moves: 500, ErrorsPer100: 0.1},
			{Phase: "middlegame", Moves: mid, ErrorsPer100: midRate},
			{Phase: "endgame", Moves: end, ErrorsPer100: endRate},
		}
	}
	if s := phaseInsight(mk(100, 400, 9, 2)); s != "" {
		t.Fatalf("small middlegame sample should give no claim, got %q", s)
	}
	if s := phaseInsight(mk(400, 400, 5.2, 3.5)); s != "" {
		t.Fatalf("a 1.49x gap should give no claim, got %q", s)
	}
	s := phaseInsight(mk(400, 300, 2, 6))
	if s == "" || s[:28] != "More errors in the endgame: " {
		t.Fatalf("got %q", s)
	}
}

func TestBuildOpeningTree(t *testing.T) {
	const me, opp = 1, 2
	g1 := makeGame(t, 30, me, opp, "1-0", []string{"e4", "e5", "Nf3", "Nc6"}, nil)
	g2 := makeGame(t, 31, me, opp, "0-1", []string{"e4", "c5", "Nf3", "d6"}, nil)
	g3 := makeGame(t, 32, me, opp, "1/2-1/2", []string{"e4", "e5", "Bc4", "Nf6"}, nil)
	g4 := makeGame(t, 33, opp, me, "1-0", []string{"d4", "d5"}, nil)
	r := Build(Input{Player: store.Player{ID: me}, Games: []store.Game{g1, g2, g3, g4}, Now: time.Unix(0, 0)}).Report
	w := r.Tree.White
	if w.Games != 3 || len(w.Children) != 1 || w.Children[0].SAN != "e4" {
		t.Fatalf("white root = %+v", w)
	}
	e4 := w.Children[0]
	// 1...e5 twice is kept; 1...c5 once is pruned.
	if len(e4.Children) != 1 || e4.Children[0].SAN != "e5" || e4.Children[0].Games != 2 {
		t.Fatalf("after 1.e4: %+v", e4.Children)
	}
	e5 := e4.Children[0]
	if e5.Wins != 1 || e5.Draws != 1 || e5.Losses != 0 || len(e5.Children) != 0 {
		t.Fatalf("1.e4 e5 node = %+v", e5)
	}
	if b := r.Tree.Black; b.Games != 1 || b.Losses != 1 || len(b.Children) != 0 {
		t.Fatalf("black root = %+v", b)
	}
}

func TestBuildSplitsByRatingGap(t *testing.T) {
	const me, opp = 1, 2
	g1 := makeGame(t, 40, me, opp, "1-0", []string{"e4", "e5"}, nil) // both 1500: within 100
	g2 := makeGame(t, 41, me, opp, "0-1", []string{"e4", "e5"}, nil)
	g2.BlackRating = 1800 // 300 higher
	g3 := makeGame(t, 42, opp, me, "1-0", []string{"d4", "d5"}, nil)
	g3.WhiteRating = 1350 // 150 lower, and they lost as Black
	r := Build(Input{Player: store.Player{ID: me}, Games: []store.Game{g1, g2, g3}, Now: time.Unix(0, 0)}).Report
	got := map[string]int{}
	for _, b := range r.ByRatingGap {
		got[b.Label] = b.Record.Games
	}
	if got["within 100"] != 1 || got["200+ higher"] != 1 || got["100–200 lower"] != 1 || len(r.ByRatingGap) != 5 {
		t.Fatalf("bands = %+v", r.ByRatingGap)
	}
	if r.ByRatingGap[4].Record.Losses != 1 {
		t.Fatalf("200+ higher should hold the loss: %+v", r.ByRatingGap[4])
	}
	// As White: 0.5 expected against the equal opponent, about 0.151 against +300.
	if w := r.Tree.White; w.Rated != 2 || w.Expected < 0.65 || w.Expected > 0.652 || w.RatedPoints != 1 {
		t.Fatalf("expected score = %v over %d rated games", w.Expected, w.Rated)
	}
	if first := r.Tree.White.Children[0].First; first == nil || !first.Equal(g1.PlayedAt) {
		t.Fatalf("first seen = %v, want %v", first, g1.PlayedAt)
	}
}

func TestConversionInsightsNeedTheInterval(t *testing.T) {
	has := func(out []string, prefix string) bool {
		for _, s := range out {
			if len(s) >= len(prefix) && s[:len(prefix)] == prefix {
				return true
			}
		}
		return false
	}
	// 3 of 5 converted: the interval is far too wide to call it a weakness.
	r := Report{Conversion: Conversion{WinningGames: 5, Converted: 3}}
	if has(insights(r), "Struggles to convert") {
		t.Fatal("5 games should not support a conversion claim")
	}
	// 10 of 20: the upper bound (about 70%) is under 75%.
	r = Report{Conversion: Conversion{WinningGames: 20, Converted: 10}}
	if !has(insights(r), "Struggles to convert") {
		t.Fatal("10 of 20 should support it")
	}
	// Saved 17 of 29 clearly lost games: the lower bound (about 41%) is over 20%.
	r = Report{Conversion: Conversion{LosingGames: 29, Saved: 17}}
	if !has(insights(r), "Dangerous when worse") {
		t.Fatal("17 of 29 should support it")
	}
}
