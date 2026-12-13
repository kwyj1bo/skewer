package engine

import (
	"context"
	"sync"
	"testing"
	"time"
)

func TestParseInfoFlipsBlackScores(t *testing.T) {
	idx, ln, ok := parseInfo("info depth 12 seldepth 18 multipv 2 score cp 35 nodes 1 pv e7e5 g1f3", false)
	if !ok || idx != 2 || ln.CP != -35 || ln.Move != "e7e5" || ln.Depth != 12 {
		t.Fatalf("bad parse: %d %+v %v", idx, ln, ok)
	}
	_, ln, ok = parseInfo("info depth 5 score mate 2 pv d1h5", true)
	if !ok || ln.Mate == nil || *ln.Mate != 2 {
		t.Fatalf("mate parse failed: %+v", ln)
	}
	if _, _, ok := parseInfo("info depth 9 score cp 10 lowerbound pv e2e4", true); ok {
		t.Fatal("bound lines must be ignored")
	}
}

func TestCollectDropsStaleDuplicateLines(t *testing.T) {
	// Search stopped during depth 15: slots 1 and 2 are new, slot 3 is from
	// depth 14 and repeats the new best move.
	best := map[int]Line{
		1: {Move: "e7e5", Depth: 15},
		2: {Move: "c7c5", Depth: 15},
		3: {Move: "e7e5", Depth: 14},
		4: {Move: "e7e6", Depth: 14},
	}
	got := collect(best, 4)
	want := []string{"e7e5", "c7c5", "e7e6"}
	if len(got) != len(want) {
		t.Fatalf("got %+v", got)
	}
	for i, w := range want {
		if got[i].Move != w {
			t.Fatalf("line %d: got %s, want %s", i, got[i].Move, w)
		}
	}
	if len(collect(map[int]Line{}, 3)) != 0 {
		t.Fatal("no lines expected")
	}
}

func newTestPool(t *testing.T, size int) *Pool {
	t.Helper()
	path, err := FindStockfish("")
	if err != nil {
		t.Skip("stockfish not installed")
	}
	p, err := NewPool("test", path, size, 16)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(p.Close)
	return p
}

func TestFindsMateInOne(t *testing.T) {
	p := newTestPool(t, 1)
	// Scholar's mate pattern: white to play Qxf7#.
	lines, err := p.Analyse(context.Background(), "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", Limits{Depth: 8})
	if err != nil {
		t.Fatal(err)
	}
	if len(lines) == 0 || lines[0].Move != "h5f7" || lines[0].Mate == nil || *lines[0].Mate != 1 {
		t.Fatalf("expected Qxf7# mate in 1, got %+v", lines)
	}
}

func TestMultiPVAndConcurrency(t *testing.T) {
	p := newTestPool(t, 2)
	var wg sync.WaitGroup
	errs := make(chan error, 6)
	for i := 0; i < 6; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			lines, err := p.Analyse(context.Background(), "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", Limits{Depth: 6, MultiPV: 3})
			if err == nil && len(lines) != 3 {
				t.Errorf("want 3 lines, got %d", len(lines))
			}
			errs <- err
		}()
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatal(err)
		}
	}
}

func TestCancelStopsSearch(t *testing.T) {
	p := newTestPool(t, 1)
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Millisecond)
	defer cancel()
	t0 := time.Now()
	lines, err := p.Analyse(ctx, "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", Limits{Depth: 60})
	if time.Since(t0) > 3*time.Second {
		t.Fatal("search did not stop on cancel")
	}
	if err != nil && len(lines) == 0 && err != context.DeadlineExceeded {
		t.Fatalf("unexpected error %v", err)
	}
	// The process must still be usable afterwards.
	if _, err := p.Analyse(context.Background(), "8/8/8/8/8/5k2/8/5K1q w - - 0 1", Limits{Depth: 4}); err != nil {
		t.Fatalf("pool unusable after cancel: %v", err)
	}
}
