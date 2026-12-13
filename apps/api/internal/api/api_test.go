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

	"github.com/jackc/pgx/v5"
	"github.com/kwyj1bo/skewer/apps/api/internal/config"

	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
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

func TestBotEndpoints(t *testing.T) {
	ts, s := newTestServer(t, nil)
	ctx := context.Background()
	p, err := store.UpsertPlayer(ctx, s.store.Pool, "chesscom", "botty")
	if err != nil {
		t.Fatal(err)
	}
	if err := s.store.SetRatings(ctx, p.ID, map[string]int{"blitz": 1400}); err != nil {
		t.Fatal(err)
	}
	get := func() map[string]any {
		r, err := http.Get(fmt.Sprintf("%s/api/players/%d/bot", ts.URL, p.ID))
		if err != nil {
			t.Fatal(err)
		}
		defer r.Body.Close()
		var out map[string]any
		_ = json.NewDecoder(r.Body).Decode(&out)
		return out
	}
	// Chess.com 1400 is about Lichess 1700.
	if out := get(); out["baseModel"] != "base-1500" || out["bot"] != nil {
		t.Fatalf("before training: %v", out)
	}
	for i := 0; i < 2; i++ {
		resp, out := postJSON(t, fmt.Sprintf("%s/api/players/%d/bot", ts.URL, p.ID), map[string]any{})
		if resp.StatusCode != 202 || out["queued"] != (i == 0) {
			t.Fatalf("train request %d: %d %v", i, resp.StatusCode, out)
		}
	}
	if job := get()["job"].(map[string]any); job["status"] != "queued" {
		t.Fatalf("job state: %v", job)
	}
	var botID int64
	if err := s.store.Pool.QueryRow(ctx, `INSERT INTO bot_models (player_id, base_model, personal, games, positions, temperature, onnx, sha256, metrics, time_class)
		VALUES ($1, 'base-1500', true, 80, 3000, 1.1, '\x01020304', 'abc', '{}', 'all') RETURNING id`, p.ID).Scan(&botID); err != nil {
		t.Fatal(err)
	}
	rapidResponse, err := http.Get(fmt.Sprintf("%s/api/players/%d/bot?timeClass=rapid", ts.URL, p.ID))
	if err != nil {
		t.Fatal(err)
	}
	var rapid map[string]any
	if err := json.NewDecoder(rapidResponse.Body).Decode(&rapid); err != nil {
		t.Fatal(err)
	}
	rapidResponse.Body.Close()
	if rapid["bot"] != nil || rapid["job"] != nil {
		t.Fatalf("cross-class bot or job: %v", rapid)
	}
	for _, tc := range []string{"rapid", "blitz"} {
		response, body := postJSON(t, fmt.Sprintf("%s/api/players/%d/bot?timeClass=%s&fullHistory=true", ts.URL, p.ID, tc), map[string]any{})
		if response.StatusCode != 202 || body["queued"] != true {
			t.Fatalf("scoped train: %d %v", response.StatusCode, body)
		}
	}
	out := get()
	if out["modelUrl"] != fmt.Sprintf("/api/bots/%d.onnx", botID) {
		t.Fatalf("modelUrl: %v", out["modelUrl"])
	}
	r, err := http.Get(ts.URL + out["modelUrl"].(string))
	if err != nil {
		t.Fatal(err)
	}
	body := new(bytes.Buffer)
	_, _ = body.ReadFrom(r.Body)
	r.Body.Close()
	if r.StatusCode != 200 || body.Len() != 4 || r.Header.Get("ETag") != `"abc"` {
		t.Fatalf("model download: %d %d %q", r.StatusCode, body.Len(), r.Header.Get("ETag"))
	}
	req, _ := http.NewRequest(http.MethodGet, ts.URL+out["modelUrl"].(string), nil)
	req.Header.Set("If-None-Match", `"abc"`)
	r2, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	r2.Body.Close()
	if r2.StatusCode != http.StatusNotModified {
		t.Fatalf("want 304, got %d", r2.StatusCode)
	}
}

func TestBaseModelFor(t *testing.T) {
	cases := []struct {
		platform string
		ratings  map[string]int
		tc, want string
	}{
		{"lichess", map[string]int{"blitz": 1200}, "", "base-1100"},
		{"lichess", map[string]int{"blitz": 1600, "rapid": 2000}, "rapid", "base-1900"},
		{"chesscom", map[string]int{"blitz": 1600}, "", "base-1900"},
		{"upload", nil, "", "base-1100"},
	}
	for _, c := range cases {
		if got := BaseModelFor(c.platform, c.ratings, c.tc); got != c.want {
			t.Errorf("%v: got %s want %s", c, got, c.want)
		}
	}
}

func TestSimilarMistakes(t *testing.T) {
	ts, s := newTestServer(t, nil)
	ctx := context.Background()
	g := sources.Game{Platform: "lichess", ExternalID: "sim1", URL: "https://lichess.org/sim1", Rated: true, TimeClass: "blitz",
		TimeControl: "180+0", PlayedAt: time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC),
		White: sources.Side{Username: "simw", Rating: 1500}, Black: sources.Side{Username: "simb", Rating: 1500},
		Result: "0-1", SAN: []string{"e4", "e5", "Qh5", "Nc6", "Qxe5", "Nxe5"}}
	var gameID int64
	if err := s.store.InTx(ctx, func(tx pgx.Tx) error {
		var err error
		gameID, _, err = store.InsertGame(ctx, tx, g)
		return err
	}); err != nil {
		t.Fatal(err)
	}
	vec := func(a, b float64) string {
		v := make([]string, 64)
		for i := range v {
			v[i] = "0"
		}
		v[0], v[1] = fmt.Sprint(a), fmt.Sprint(b)
		return "[" + strings.Join(v, ",") + "]"
	}
	// White's moves at plies 1, 3, 5; embeddings make ply 3 the nearest to ply 1.
	for ply, emb := range map[int]string{1: vec(1, 0), 3: vec(0.9, 0.1), 5: vec(0, 1)} {
		if _, err := s.store.Pool.Exec(ctx, `INSERT INTO mistakes (game_id, ply, mover_id, hash_before, judgement, win_drop, played_uci, best_uci, phase)
			SELECT game_id, ply, mover_id, hash_before, 'mistake', 0.25, move_uci, NULL, phase FROM game_moves WHERE game_id = $1 AND ply = $2`, gameID, ply); err != nil {
			t.Fatal(err)
		}
		if _, err := s.store.Pool.Exec(ctx, `INSERT INTO mistake_embeddings (game_id, ply, player_id, embedding, missed, allowed, model)
			SELECT game_id, ply, mover_id, $3::vector, '{"fork": 0.7}', '{}', 'test' FROM mistakes WHERE game_id = $1 AND ply = $2`, gameID, ply, emb); err != nil {
			t.Fatal(err)
		}
	}
	r, err := http.Get(fmt.Sprintf("%s/api/mistakes/%d/1/similar", ts.URL, gameID))
	if err != nil {
		t.Fatal(err)
	}
	defer r.Body.Close()
	var out struct {
		Similar []similarMistake `json:"similar"`
	}
	_ = json.NewDecoder(r.Body).Decode(&out)
	if len(out.Similar) != 2 || out.Similar[0].Ply != 3 || out.Similar[0].Played != "Qh5" || out.Similar[0].Missed["fork"] != 0.7 {
		t.Fatalf("unexpected: %+v", out.Similar)
	}
	if out.Similar[0].Similarity <= out.Similar[1].Similarity {
		t.Fatalf("results must be ordered by similarity: %+v", out.Similar)
	}
}
