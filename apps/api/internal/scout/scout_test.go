package scout

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/report"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
)

type fakeFetcher struct {
	games []sources.Game
	calls []sources.FetchOptions
}

func (f *fakeFetcher) Platform() string { return sources.PlatformLichess }
func (f *fakeFetcher) CurrentRatings(context.Context, string) (map[string]int, error) {
	return map[string]int{"blitz": 1600}, nil
}
func (f *fakeFetcher) FetchGames(_ context.Context, _ string, opt sources.FetchOptions, emit func(sources.Game) error) error {
	f.calls = append(f.calls, opt)
	for _, g := range f.games {
		if !opt.Since.IsZero() && !g.PlayedAt.After(opt.Since) {
			continue
		}
		if err := emit(g); err != nil {
			return err
		}
	}
	return nil
}

func game(id int, white, black, result string, sans ...string) sources.Game {
	return sources.Game{Platform: sources.PlatformLichess, ExternalID: fmt.Sprintf("g%d", id), URL: "https://lichess.org/x",
		Rated: true, TimeClass: "blitz", TimeControl: "180+0", PlayedAt: time.Date(2026, 11, id, 12, 0, 0, 0, time.UTC),
		White: sources.Side{Username: white, Rating: 1600}, Black: sources.Side{Username: black, Rating: 1600},
		Result: result, Termination: "resign", SAN: sans}
}

func TestPipelineEndToEnd(t *testing.T) {
	pool := testutil.DB(t)
	path, err := engine.FindStockfish("")
	if err != nil {
		t.Skip("stockfish not installed")
	}
	engines, err := engine.NewPool("batch", path, 2, 16)
	if err != nil {
		t.Fatal(err)
	}
	defer engines.Close()
	f := &fakeFetcher{games: []sources.Game{
		// Our player blunders the queen in game 1.
		game(1, "target", "a", "0-1", "e4", "e5", "Qh5", "Nc6", "Qxe5", "Nxe5"),
		game(2, "b", "target", "1-0", "d4", "d5", "c4", "e6"),
		game(3, "target", "c", "1-0", "e4", "c5", "Nf3", "d6"),
	}}
	st := store.New(pool)
	svc := &Service{Store: st, Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: f}, Engines: engines, Depth: 8, Log: testutil.Logger()}
	ctx := context.Background()

	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "Target")
	if err != nil {
		t.Fatal(err)
	}
	sc, err := store.CreateScout(ctx, pool, player.ID, "blitz", 10, nil)
	if err != nil {
		t.Fatal(err)
	}
	payload, _ := json.Marshal(Payload{ScoutID: sc.ID})
	job := queue.Job{Payload: payload, Attempts: 1, MaxAttempts: 5}
	if err := svc.handleFetch(ctx, job); err != nil {
		t.Fatal(err)
	}
	// Running the same fetch twice (at-least-once delivery) must be harmless.
	if err := svc.handleFetch(ctx, job); err != nil {
		t.Fatal(err)
	}
	var n int
	_ = pool.QueryRow(ctx, `SELECT count(*) FROM games`).Scan(&n)
	if n != 3 {
		t.Fatalf("want 3 games stored once, got %d", n)
	}
	if err := svc.handleAnalyse(ctx, job); err != nil {
		t.Fatal(err)
	}
	got, err := st.Scout(ctx, sc.ID)
	if err != nil || got.Status != "done" {
		t.Fatalf("scout not done: %+v %v", got, err)
	}
	var rep report.Report
	if err := json.Unmarshal(got.Report, &rep); err != nil {
		t.Fatal(err)
	}
	if rep.GamesAnalysed != 3 || rep.AsWhite.Games != 2 || rep.AsBlack.Games != 1 {
		t.Fatalf("report counts wrong: %+v", rep.Overall)
	}
	found := false
	for _, m := range rep.Mistakes {
		if m.Played == "Qxe5+" && m.Judgement == "blunder" && m.Best != "" {
			found = true
		}
	}
	if !found {
		t.Fatalf("queen blunder Qxe5+ not reported: %+v", rep.Mistakes)
	}
	// The ML follow-up job was queued in the same transaction.
	_ = pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind = $1`, KindPatterns).Scan(&n)
	if n != 1 {
		t.Fatalf("patterns job not enqueued")
	}
	// ...and so was the deep check, and the manifest lists the report's games.
	_ = pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind = $1`, KindDeep).Scan(&n)
	if n != 1 {
		t.Fatalf("deep job not enqueued")
	}
	_ = pool.QueryRow(ctx, `SELECT count(*) FROM scout_games WHERE scout_id::text = $1`, sc.ID).Scan(&n)
	if n != 3 {
		t.Fatalf("manifest has %d games, want 3", n)
	}
	if rep.PlayerMoves == 0 || rep.ScoredMoves != rep.PlayerMoves {
		t.Fatalf("coverage = %d of %d", rep.ScoredMoves, rep.PlayerMoves)
	}

	// A second scout with the same filters fetches incrementally (Since set).
	sc2, _ := store.CreateScout(ctx, pool, player.ID, "blitz", 3, nil)
	payload2, _ := json.Marshal(Payload{ScoutID: sc2.ID})
	if err := svc.handleFetch(ctx, queue.Job{Payload: payload2, Attempts: 1, MaxAttempts: 5}); err != nil {
		t.Fatal(err)
	}
	last := f.calls[len(f.calls)-1]
	if last.Since.IsZero() {
		t.Fatal("second fetch should be incremental")
	}
}

func TestFailOnDeadMarksScoutFailed(t *testing.T) {
	pool := testutil.DB(t)
	st := store.New(pool)
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "Stuck")
	if err != nil {
		t.Fatal(err)
	}
	sc, _ := store.CreateScout(ctx, pool, player.ID, "blitz", 20, nil)
	payload, _ := json.Marshal(Payload{ScoutID: sc.ID})

	// An enrichment job dying must not touch the scout.
	FailOnDead(ctx, st, testutil.Logger(), queue.Job{Kind: KindDeep, Payload: payload}, errors.New("boom"))
	if got, _ := st.Scout(ctx, sc.ID); got.Status == "failed" {
		t.Fatal("deep job failure should not fail the scout")
	}
	FailOnDead(ctx, st, testutil.Logger(), queue.Job{Kind: KindAnalyse, Payload: payload}, errors.New("boom"))
	got, _ := st.Scout(ctx, sc.ID)
	if got.Status != "failed" || got.Error == nil {
		t.Fatalf("scout = %+v, want failed", got)
	}
}
