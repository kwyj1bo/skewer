package api

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/backend/internal/config"
	"github.com/kwyj1bo/skewer/backend/internal/engine"
	"github.com/kwyj1bo/skewer/backend/internal/store"
	"github.com/kwyj1bo/skewer/backend/internal/testutil"
)

const uploadPGN = `[Event "Club"]
[White "Magnus Test"]
[Black "Club Player"]
[Result "1-0"]
[Date "2026.10.01"]
[TimeControl "5400+30"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0

[Event "Club"]
[White "Club Player"]
[Black "Magnus Test"]
[Result "0-1"]
[Date "2026.10.08"]

1. d4 Nf6 2. c4 e6 0-1

[Event "Club"]
[White "Magnus Test"]
[Black "Someone Else"]
[Result "1/2-1/2"]
[Date "2026.10.15"]

1. e4 c5 2. Nf3 d6 1/2-1/2
`

func newTestServer(t *testing.T, mutate func(*config.Config)) (*httptest.Server, *Server) {
	t.Helper()
	pool := testutil.DB(t)
	path, err := engine.FindStockfish("")
	if err != nil {
		t.Skip("stockfish not installed")
	}
	engines, err := engine.NewPool("interactive", path, 1, 16)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(engines.Close)
	cfg, err := config.Load()
	if err != nil {
		t.Fatal(err)
	}
	cfg.RateAnonPerMin = 10_000
	if mutate != nil {
		mutate(&cfg)
	}
	hub := NewHub(pool, testutil.Logger())
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	go hub.Run(ctx)
	s := NewServer(cfg, testutil.Logger(), store.New(pool), engines, hub)
	ts := httptest.NewServer(s.Handler())
	t.Cleanup(ts.Close)
	return ts, s
}

func postJSON(t *testing.T, url string, body any) (*http.Response, map[string]any) {
	t.Helper()
	b, _ := json.Marshal(body)
	resp, err := http.Post(url, "application/json", bytes.NewReader(b))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var out map[string]any
	_ = json.NewDecoder(resp.Body).Decode(&out)
	return resp, out
}

func TestCreateScoutValidationAndIdempotency(t *testing.T) {
	ts, _ := newTestServer(t, nil)
	resp, _ := postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "lichess", "username": "bad name!"})
	if resp.StatusCode != 400 {
		t.Fatalf("bad username: want 400, got %d", resp.StatusCode)
	}
	resp, _ = postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "lichess", "username": "someone", "maxGames": 5})
	if resp.StatusCode != 400 {
		t.Fatalf("maxGames 5: want 400, got %d", resp.StatusCode)
	}
	resp, first := postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "lichess", "username": "Someone", "timeClass": "blitz", "maxGames": 50})
	if resp.StatusCode != 202 {
		t.Fatalf("want 202, got %d %v", resp.StatusCode, first)
	}
	resp, second := postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "lichess", "username": "someone", "timeClass": "blitz", "maxGames": 50})
	if resp.StatusCode != 200 || second["id"] != first["id"] {
		t.Fatalf("repeat request must return the same scout: %d %v vs %v", resp.StatusCode, second["id"], first["id"])
	}
	r, err := http.Get(ts.URL + "/api/scouts/" + first["id"].(string))
	if err != nil || r.StatusCode != 200 {
		t.Fatalf("get scout: %v %d", err, r.StatusCode)
	}
	r.Body.Close()
}

func TestUploadThenBookAndScout(t *testing.T) {
	ts, s := newTestServer(t, nil)
	resp, err := http.Post(ts.URL+"/api/uploads", "text/plain", strings.NewReader(uploadPGN))
	if err != nil {
		t.Fatal(err)
	}
	var up struct {
		Games   int `json:"games"`
		Added   int `json:"added"`
		Players []struct {
			Username string `json:"username"`
			Games    int    `json:"games"`
		} `json:"players"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&up)
	resp.Body.Close()
	if up.Games != 3 || up.Added != 3 || up.Players[0].Username != "Magnus Test" || up.Players[0].Games != 3 {
		t.Fatalf("unexpected upload result: %+v", up)
	}
	// Uploading again adds nothing (idempotent ingestion).
	resp, _ = http.Post(ts.URL+"/api/uploads", "text/plain", strings.NewReader(uploadPGN))
	_ = json.NewDecoder(resp.Body).Decode(&up)
	resp.Body.Close()
	if up.Added != 0 {
		t.Fatalf("re-upload should add 0 games, added %d", up.Added)
	}

	p, err := s.store.PlayerByName(context.Background(), "upload", "magnus test")
	if err != nil {
		t.Fatal(err)
	}
	start := "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
	r, err := http.Get(fmt.Sprintf("%s/api/players/%d/moves?fen=%s", ts.URL, p.ID, url.QueryEscape(start)))
	if err != nil {
		t.Fatal(err)
	}
	var book struct {
		Total int `json:"total"`
		Moves []struct {
			SAN   string  `json:"san"`
			Count int     `json:"count"`
			Score float64 `json:"score"`
		} `json:"moves"`
	}
	_ = json.NewDecoder(r.Body).Decode(&book)
	r.Body.Close()
	if book.Total != 2 || book.Moves[0].SAN != "e4" || book.Moves[0].Count != 2 || book.Moves[0].Score != 0.75 {
		t.Fatalf("book wrong: %+v", book)
	}

	resp2, out := postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "upload", "username": "Magnus Test", "maxGames": 10})
	if resp2.StatusCode != 202 {
		t.Fatalf("upload scout: want 202, got %d %v", resp2.StatusCode, out)
	}
	resp3, _ := postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "upload", "username": "Nobody Here", "maxGames": 10})
	if resp3.StatusCode != 404 {
		t.Fatalf("unknown upload player: want 404, got %d", resp3.StatusCode)
	}
}

func TestAnalyseEndpoint(t *testing.T) {
	ts, _ := newTestServer(t, nil)
	resp, out := postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "multiPv": 2, "moveTimeMs": 200})
	if resp.StatusCode != 200 {
		t.Fatalf("analyse: %d %v", resp.StatusCode, out)
	}
	lines := out["lines"].([]any)
	first := lines[0].(map[string]any)
	if first["san"] != "Qxf7#" {
		t.Fatalf("want Qxf7#, got %v", first)
	}
	resp, out = postJSON(t, ts.URL+"/api/analyse", map[string]any{
		"fen": "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "multiPv": 2, "moveTimeMs": 200})
	if out["cached"] != true {
		t.Fatalf("second identical request should hit the LRU cache: %v", out)
	}
	resp, _ = postJSON(t, ts.URL+"/api/analyse", map[string]any{"fen": "not a fen"})
	if resp.StatusCode != 400 {
		t.Fatalf("bad fen: want 400, got %d", resp.StatusCode)
	}
}

func TestRateLimit(t *testing.T) {
	ts, _ := newTestServer(t, func(c *config.Config) { c.RateAnonPerMin = 1 })
	// The bucket allows a burst of 30, then refuses.
	var last int
	for i := 0; i < 40; i++ {
		r, err := http.Get(ts.URL + "/api/me")
		if err != nil {
			t.Fatal(err)
		}
		r.Body.Close()
		last = r.StatusCode
	}
	if last != 429 {
		t.Fatalf("want 429 after the burst, got %d", last)
	}
}

func TestSafeReturnTo(t *testing.T) {
	for in, want := range map[string]string{"/scout/x": "/scout/x", "//evil.com": "/", "https://evil.com": "/", "/\\evil": "/"} {
		if got := safeReturnTo(in); got != want {
			t.Errorf("%q: got %q want %q", in, got, want)
		}
	}
}

func TestScoutEventsStream(t *testing.T) {
	ts, _ := newTestServer(t, nil)
	_, sc := postJSON(t, ts.URL+"/api/scouts", map[string]any{"platform": "lichess", "username": "streamer", "maxGames": 20})
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, ts.URL+"/api/scouts/"+sc["id"].(string)+"/events", nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if ct := resp.Header.Get("Content-Type"); ct != "text/event-stream" {
		t.Fatalf("content type %q", ct)
	}
	if cc := resp.Header.Get("Cache-Control"); !strings.Contains(cc, "no-transform") {
		t.Fatalf("SSE must be marked no-transform so proxies don't buffer it, got %q", cc)
	}
	buf := make([]byte, 256)
	n, _ := resp.Body.Read(buf)
	if !strings.Contains(string(buf[:n]), `"status":"queued"`) {
		t.Fatalf("first event should carry the current state, got %q", buf[:n])
	}
	r, _ := http.Get(ts.URL + "/api/scouts/00000000-0000-0000-0000-000000000000/events")
	if r.StatusCode != 404 {
		t.Fatalf("unknown scout: want 404, got %d", r.StatusCode)
	}
	r.Body.Close()
}
