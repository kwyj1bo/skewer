package api

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"sync/atomic"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/config"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
)

const blackMateFEN = "rnb1k1nr/pppp1ppp/8/2b1p3/4P2q/2N2N2/PPPP1PPP/R1BQKB1R b KQkq - 4 4"
const startingFEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

func TestAnalyseRestrictedBlackRoot(t *testing.T) {
	ts, _ := newTestServer(t, nil)
	resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": blackMateFEN, "multiPv": 8, "moveTimeMs": 100,
		"searchMoves": []string{"h4f2"},
	})
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("restricted analysis: %d %v", resp.StatusCode, out)
	}
	lines := out["lines"].([]any)
	if len(lines) != 1 {
		t.Fatalf("want one restricted line, got %v", lines)
	}
	line := lines[0].(map[string]any)
	if line["move"] != "h4f2" || line["san"] != "Qxf2#" || line["mate"] != float64(-1) || line["cp"] != float64(-1000) {
		t.Fatalf("want Black's mate scored from White's view, got %v", line)
	}
}

func TestAnalyseRootValidation(t *testing.T) {
	// Invalid roots must fail before touching either the engine or database.
	s := NewServer(config.Config{}, testutil.Logger(), nil, nil, nil)
	ts := httptest.NewServer(s.Handler())
	t.Cleanup(ts.Close)
	cases := []struct {
		name  string
		fen   string
		moves any
	}{
		{"illegal", startingFEN, []string{"e2e5"}},
		{"wrong side", startingFEN, []string{"e7e5"}},
		{"null move", startingFEN, []string{"0000"}},
		{"empty move", startingFEN, []string{""}},
		{"command injection", startingFEN, []string{"e2e4\nquit"}},
		{"extra tokens", startingFEN, []string{"e2e4 depth 99"}},
		{"invalid promotion", startingFEN, []string{"e2e4q"}},
		{"not an array", startingFEN, "e2e4"},
		{"not strings", startingFEN, []int{1}},
		{"null element", startingFEN, []any{nil}},
		{"too many", startingFEN, []string{"a2a3", "a2a4", "b2b3", "b2b4", "c2c3", "c2c4", "d2d3", "d2d4", "e2e3"}},
		{"too many duplicates", startingFEN, []string{"e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4"}},
		{"terminal position", "7k/6Q1/5K2/8/8/8/8/8 b - - 0 1", []string{"h8h7"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{"fen": tc.fen, "searchMoves": tc.moves})
			if resp.StatusCode != http.StatusBadRequest || out["error"] == nil {
				t.Fatalf("want validation error, got %d %v", resp.StatusCode, out)
			}
		})
	}
	for _, moves := range []any{nil, []string{}} {
		resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
			"fen": "7k/6Q1/5K2/8/8/8/8/8 b - - 0 1", "searchMoves": moves,
		})
		if resp.StatusCode != http.StatusOK || len(out["lines"].([]any)) != 0 || out["gameOver"] == nil {
			t.Fatalf("want terminal response, got %d %v", resp.StatusCode, out)
		}
	}
}

func TestAnalyseRestrictedMultiPVAndCache(t *testing.T) {
	ts, s := newTestServer(t, nil)
	moves := []string{"a2a3", "a2a4", "b2b3", "b2b4", "c2c3", "c2c4", "d2d3", "d2d4"}
	resp, first := postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": startingFEN, "searchMoves": moves, "multiPv": 99, "moveTimeMs": 150,
	})
	if resp.StatusCode != http.StatusOK || len(first["lines"].([]any)) != 8 {
		t.Fatalf("want all eight restricted lines, got %d %v", resp.StatusCode, first)
	}
	seen := map[string]bool{}
	for _, raw := range first["lines"].([]any) {
		seen[raw.(map[string]any)["move"].(string)] = true
	}
	for _, move := range moves {
		if !seen[move] {
			t.Fatalf("missing restricted move %s in %v", move, first)
		}
	}
	for i, j := 0, len(moves)-1; i < j; i, j = i+1, j-1 {
		moves[i], moves[j] = moves[j], moves[i]
	}
	_, cached := postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": startingFEN, "searchMoves": moves, "multiPv": 8, "moveTimeMs": 150,
	})
	if cached["cached"] != true || !reflect.DeepEqual(first["lines"], cached["lines"]) {
		t.Fatalf("reordered roots should hit the same cache: %v", cached)
	}
	resp, unrestricted := postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": startingFEN, "multiPv": 99, "moveTimeMs": 150,
	})
	if resp.StatusCode != http.StatusOK || len(unrestricted["lines"].([]any)) != 5 || unrestricted["cached"] == true {
		t.Fatalf("unrestricted searches still cap MultiPV at five: %d %v", resp.StatusCode, unrestricted)
	}
	if s.analysisCache.Len() != 2 {
		t.Fatalf("restricted and unrestricted searches must have separate cache entries")
	}
	for _, moves := range []any{nil, []string{}} {
		_, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
			"fen": startingFEN, "searchMoves": moves, "multiPv": 5, "moveTimeMs": 150,
		})
		if out["cached"] != true || !reflect.DeepEqual(out["lines"], unrestricted["lines"]) {
			t.Fatalf("empty roots must retain unrestricted behavior: %v", out)
		}
	}
}

func TestAnalyseRestrictedTimeBounds(t *testing.T) {
	ts, _ := newTestServer(t, func(c *config.Config) { c.InteractiveMS = 30 })
	for _, tc := range []struct{ requested, bounded int }{{0, 30}, {-1, 30}, {100000, 3000}} {
		started := time.Now()
		resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
			"fen": startingFEN, "searchMoves": []string{"e2e4"}, "multiPv": -1, "moveTimeMs": tc.requested,
		})
		if resp.StatusCode != http.StatusOK || time.Since(started) > 5*time.Second {
			t.Fatalf("restricted search exceeded its time bound: %d %v", resp.StatusCode, out)
		}
		_, cached := postJSON(t, ts.URL+"/api/analyse", map[string]any{
			"fen": startingFEN, "searchMoves": []string{"e2e4"}, "multiPv": 1, "moveTimeMs": tc.bounded,
		})
		if cached["cached"] != true || !reflect.DeepEqual(out["lines"], cached["lines"]) {
			t.Fatalf("request must use bounded time %d in its cache key: %v", tc.bounded, cached)
		}
	}
}

func TestAnalyseRootSingleflightIsolation(t *testing.T) {
	ts, s := newTestServer(t, nil)
	var searches atomic.Int32
	s.engines.OnSearch = func(_ string, _ time.Duration, _ error) { searches.Add(1) }
	// Each pair must share work; different root sets must run their own search.
	t.Run("concurrent", func(t *testing.T) {
		for _, move := range []string{"e2e4", "d2d4"} {
			for i := 0; i < 2; i++ {
				t.Run(fmt.Sprintf("%s/%d", move, i), func(t *testing.T) {
					t.Parallel()
					resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
						"fen": startingFEN, "searchMoves": []string{move}, "moveTimeMs": 150,
					})
					if resp.StatusCode != http.StatusOK {
						t.Fatalf("analysis: %d %v", resp.StatusCode, out)
					}
					lines := out["lines"].([]any)
					if len(lines) != 1 || lines[0].(map[string]any)["move"] != move {
						t.Fatalf("root sets shared the wrong search: %v", out)
					}
				})
			}
		}
	})
	if searches.Load() != 2 {
		t.Fatalf("want two searches for two root sets, got %d", searches.Load())
	}
	_, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": startingFEN, "searchMoves": []string{"e2e4", "e2e4"}, "moveTimeMs": 150,
	})
	if out["cached"] != true || searches.Load() != 2 {
		t.Fatalf("duplicate roots must use the canonical cache entry: %v", out)
	}
	resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{"fen": startingFEN, "moveTimeMs": 150})
	if resp.StatusCode != http.StatusOK || out["cached"] == true || searches.Load() != 3 {
		t.Fatalf("unrestricted search must not reuse a restricted result: %d %v", resp.StatusCode, out)
	}
}

func TestAnalyseRestrictedDoesNotPersistUniversalEval(t *testing.T) {
	ts, s := newTestServer(t, nil)
	ctx := context.Background()
	pos, err := chessx.ParseFEN(startingFEN)
	if err != nil {
		t.Fatal(err)
	}
	hash := chessx.HashKey(pos)
	for i, move := range []string{"e2e4", "d2d4"} {
		if i == 1 {
			if err := s.store.PutPosition(ctx, hash, chessx.NormalizeFEN(startingFEN)); err != nil {
				t.Fatal(err)
			}
			if err := s.store.PutEval(ctx, hash, store.StoredEval{Eval: chessx.Eval{CP: 42}, BestMove: "g1f3", Source: "stockfish"}); err != nil {
				t.Fatal(err)
			}
		}
		resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
			"fen": startingFEN, "searchMoves": []string{move}, "moveTimeMs": 100,
		})
		if resp.StatusCode != http.StatusOK || out["lines"].([]any)[0].(map[string]any)["depth"].(float64) <= 0 {
			t.Fatalf("want a completed restricted evaluation: %d %v", resp.StatusCode, out)
		}
		evals, err := s.store.Evals(ctx, []int64{hash}, 0)
		if err != nil {
			t.Fatal(err)
		}
		if i == 0 && len(evals) != 0 {
			t.Fatalf("restricted evaluation created a universal cache row: %+v", evals)
		}
		if i == 1 && (evals[hash].BestMove != "g1f3" || evals[hash].Eval.CP != 42 || evals[hash].Depth != 0) {
			t.Fatalf("restricted evaluation overwrote the universal cache: %+v", evals)
		}
	}
	resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{"fen": startingFEN, "moveTimeMs": 100})
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("unrestricted analysis: %d %v", resp.StatusCode, out)
	}
	evals, err := s.store.Evals(ctx, []int64{hash}, 1)
	if err != nil || evals[hash].BestMove != out["lines"].([]any)[0].(map[string]any)["move"] {
		t.Fatalf("unrestricted evaluation must still persist: %+v, %v", evals, err)
	}
}
