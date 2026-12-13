package scout

import (
	"context"
	"errors"
	"sync"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/report"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

// fakeEngine answers by normalised FEN; every call is counted.
type fakeEngine struct {
	mu    sync.Mutex
	byFEN map[string][]engine.Line
	calls int
}

func (f *fakeEngine) Analyse(_ context.Context, fen string, lim engine.Limits) ([]engine.Line, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls++
	ls, ok := f.byFEN[chessx.NormalizeFEN(fen)]
	if !ok {
		return nil, errors.New("unknown position " + fen)
	}
	if lim.MultiPV < len(ls) {
		ls = ls[:lim.MultiPV]
	}
	return ls, nil
}

type memCache struct {
	mu sync.Mutex
	m  map[[2]int64][]store.EngineLine
}

func (c *memCache) Lines(_ context.Context, h int64, depth, mpv int, _ string) ([]store.EngineLine, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if ls, ok := c.m[[2]int64{h, int64(depth*10 + mpv)}]; ok {
		return ls, nil
	}
	return nil, store.ErrNotFound
}

func (c *memCache) PutLines(_ context.Context, h int64, depth, mpv int, _ string, ls []store.EngineLine) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.m[[2]int64{h, int64(depth*10 + mpv)}] = ls
	return nil
}

func cp(v int) chessx.Eval { return chessx.Eval{CP: v} }
func mate(n int) chessx.Eval {
	return chessx.Eval{Mate: &n}
}

func line(move string, e chessx.Eval, pv ...string) engine.Line {
	return engine.Line{Move: move, Eval: e, CP: e.WhiteCP(), Mate: e.Mate, PV: append([]string{move}, pv...), Depth: 18}
}

// Scholar's mate setup: after 1.e4 e5 2.Bc4 Nc6 3.Qh5, Black plays 3...Nf6??
// and White mates with Qxf7#.
const (
	fenBeforeNf6 = "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq -"
	fenAfterNf6  = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq -"
)

func blackMistake() report.MistakeOut {
	return report.MistakeOut{GameID: 7, Ply: 6, FEN: fenBeforeNf6, Played: "Nf6", PlayedUCI: "g8f6",
		PlayerColor: "black", MoveNumber: "3...", Phase: "opening", Judgement: "blunder", GameURL: "https://x/7"}
}

func TestBuildPuzzleMateInOneIsUniqueAndEasy(t *testing.T) {
	lines := []store.EngineLine{
		{Move: "h5f7", Mate: ptr(1), CP: 1000, PV: []string{"h5f7"}},
		{Move: "h5e5", CP: 50, PV: []string{"h5e5"}},
		{Move: "d2d3", CP: 20, PV: []string{"d2d3"}},
	}
	pz := BuildPuzzle(blackMistake(), fenAfterNf6, lines, true)
	if pz == nil {
		t.Fatal("expected a puzzle")
	}
	if len(pz.Solutions) != 1 || pz.Solutions[0].SAN != "Qxf7#" {
		t.Fatalf("solutions = %+v", pz.Solutions)
	}
	if !pz.Unique || pz.Difficulty != "easy" || pz.SolverColor != "white" {
		t.Fatalf("unique=%v difficulty=%s colour=%s", pz.Unique, pz.Difficulty, pz.SolverColor)
	}
	if *pz.Solutions[0].Mate != 1 || pz.Solutions[0].Chances < 0.9 {
		t.Fatalf("solver view wrong: %+v", pz.Solutions[0])
	}
	if len(pz.Others) != 2 {
		t.Fatalf("others = %+v", pz.Others)
	}
}

func TestBuildPuzzleAcceptsEveryNearEqualMove(t *testing.T) {
	// Two moves keep almost the same advantage: both must be accepted.
	lines := []store.EngineLine{
		{Move: "h5f7", CP: 600, PV: []string{"h5f7"}},
		{Move: "h5e5", CP: 560, PV: []string{"h5e5"}},
		{Move: "d2d3", CP: 0, PV: []string{"d2d3"}},
	}
	pz := BuildPuzzle(blackMistake(), fenAfterNf6, lines, true)
	if pz == nil || len(pz.Solutions) != 2 || pz.Unique {
		t.Fatalf("got %+v", pz)
	}
}

func TestBuildPuzzleSolverIsBlack(t *testing.T) {
	// Scores are White's view; for a Black solver -500 is +500.
	m := report.MistakeOut{GameID: 1, Ply: 5, FEN: "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -",
		Played: "Nxe5", PlayedUCI: "f3e5", PlayerColor: "white"}
	after := "rnbqkbnr/pppp1ppp/8/4N3/4P3/8/PPPP1PPP/RNBQKB1R b KQkq -"
	lines := []store.EngineLine{{Move: "d8e7", CP: -500, PV: []string{"d8e7"}}}
	pz := BuildPuzzle(m, after, lines, false)
	if pz == nil || pz.SolverColor != "black" || pz.Solutions[0].CP != 500 || pz.Solutions[0].Chances <= 0 {
		t.Fatalf("got %+v", pz)
	}
}

func TestBuildPuzzleSkipsPositionsWithNothingToFind(t *testing.T) {
	lines := []store.EngineLine{{Move: "d2d3", CP: 40, PV: []string{"d2d3"}}}
	if pz := BuildPuzzle(blackMistake(), fenAfterNf6, lines, true); pz != nil {
		t.Fatalf("expected nil, got %+v", pz)
	}
}

func TestDeepRunConfirmsRefutesAndCaches(t *testing.T) {
	fe := &fakeEngine{byFEN: map[string][]engine.Line{
		fenBeforeNf6: {line("g7g6", cp(-30))},
		fenAfterNf6:  {line("h5f7", mate(1)), line("h5e5", cp(50)), line("d2d3", cp(20))},
	}}
	// A second "mistake" that the deep search does not support: after
	// 1.e4 e5 2.Nf3 the move 2...Nc6 keeps the balance.
	okBefore := "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -"
	okAfter := "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -"
	fe.byFEN[okBefore] = []engine.Line{line("b8c6", cp(30))}
	fe.byFEN[okAfter] = []engine.Line{line("f1b5", cp(35)), line("d2d4", cp(30)), line("f1c4", cp(25))}
	ok := report.MistakeOut{GameID: 8, Ply: 4, FEN: okBefore, Played: "Nc6", PlayedUCI: "b8c6", PlayerColor: "black"}

	d := &Deep{Engine: fe, Name: "fake", Cache: &memCache{m: map[[2]int64][]store.EngineLine{}}, Depth: 18, Workers: 2}
	res, err := d.Run(context.Background(), []report.MistakeOut{blackMistake(), ok})
	if err != nil {
		t.Fatal(err)
	}
	if res.Checked != 2 || res.Confirmed != 1 || len(res.Refuted) != 1 || res.Refuted[0].GameID != 8 {
		t.Fatalf("result = %+v", res)
	}
	if len(res.Puzzles) != 1 || res.Puzzles[0].Solutions[0].SAN != "Qxf7#" || res.Puzzles[0].Judgement != "blunder" {
		t.Fatalf("puzzles = %+v", res.Puzzles)
	}
	calls := fe.calls
	if _, err := d.Run(context.Background(), []report.MistakeOut{blackMistake(), ok}); err != nil {
		t.Fatal(err)
	}
	if fe.calls != calls {
		t.Fatalf("second run searched again: %d -> %d calls", calls, fe.calls)
	}
}

func TestDeepRunStopsOnCancel(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	d := &Deep{Engine: &fakeEngine{byFEN: map[string][]engine.Line{}}, Name: "fake", Depth: 18, Workers: 2}
	if _, err := d.Run(ctx, []report.MistakeOut{blackMistake(), blackMistake(), blackMistake()}); !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v, want context.Canceled", err)
	}
}

func ptr(n int) *int { return &n }

func TestDeepRunRecordsDeepSeverityAndBestMove(t *testing.T) {
	fe := &fakeEngine{byFEN: map[string][]engine.Line{
		fenBeforeNf6: {line("g7g6", cp(-30))},
		fenAfterNf6:  {line("h5f7", mate(1)), line("h5e5", cp(50)), line("d2d3", cp(20))},
	}}
	d := &Deep{Engine: fe, Name: "fake", Depth: 18, Workers: 1}
	res, err := d.Run(context.Background(), []report.MistakeOut{blackMistake()})
	if err != nil {
		t.Fatal(err)
	}
	c := res.Checks[0]
	// Black was +0.3 (mover's view) before and is mated after.
	if !c.Confirmed || c.Judgement != "blunder" || c.Best != "g6" || c.EvalBefore != 30 || c.EvalAfter != -1000 {
		t.Fatalf("check = %+v", c)
	}
}

func TestDeepRunFailsWhenTheEngineFails(t *testing.T) {
	// No position is known to the fake engine: every search fails.
	d := &Deep{Engine: &fakeEngine{byFEN: map[string][]engine.Line{}}, Name: "fake", Depth: 18, Workers: 2}
	if _, err := d.Run(context.Background(), []report.MistakeOut{blackMistake(), blackMistake()}); err == nil {
		t.Fatal("expected an error so the job is retried, got a result")
	}
}

func TestDeepCheckJudgesAStalematingMove(t *testing.T) {
	// White has mate in 2 but plays Qf7, stalemate: a blunder, and no puzzle
	// (Black has no move to find).
	before := "7k/8/6Q1/8/8/8/8/K7 w - -"
	fe := &fakeEngine{byFEN: map[string][]engine.Line{before: {line("g6g7", mate(1))}}}
	m := report.MistakeOut{GameID: 3, Ply: 61, FEN: before, Played: "Qf7", PlayedUCI: "g6f7", PlayerColor: "white"}
	d := &Deep{Engine: fe, Name: "fake", Depth: 18, Workers: 1}
	res, err := d.Run(context.Background(), []report.MistakeOut{m})
	if err != nil {
		t.Fatal(err)
	}
	if res.Confirmed != 1 || res.Checks[0].Judgement != "blunder" || res.Checks[0].EvalAfter != 0 || len(res.Puzzles) != 0 {
		t.Fatalf("result = %+v", res)
	}
}
