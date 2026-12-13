package scout

import (
	"context"
	"encoding/json"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
)

func TestBotFetchStoresGamesThenQueuesTraining(t *testing.T) {
	pool := testutil.DB(t)
	f := &fakeFetcher{games: []sources.Game{
		game(1, "target", "a", "1-0", "e4", "e5", "Nf3", "Nc6"),
		game(2, "b", "target", "0-1", "d4", "d5", "c4", "e6"),
	}}
	svc := &Service{Store: store.New(pool), Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: f}, Log: testutil.Logger(), BotGames: 50}
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "Target")
	if err != nil {
		t.Fatal(err)
	}
	payload, _ := json.Marshal(BotPayload{PlayerID: player.ID, TimeClass: "blitz"})
	if err := svc.handleBotFetch(ctx, queue.Job{Payload: payload, Attempts: 1, MaxAttempts: 3}); err != nil {
		t.Fatal(err)
	}
	if len(f.calls) != 1 || f.calls[0].Max != 50 || f.calls[0].TimeClass != "blitz" {
		t.Fatalf("fetch options: %+v", f.calls)
	}
	var moves, queued int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM game_moves WHERE mover_id = $1`, player.ID).Scan(&moves); err != nil {
		t.Fatal(err)
	}
	if moves != 4 {
		t.Fatalf("stored %d of the player's moves, want 4", moves)
	}
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind = $1 AND (payload->>'playerId')::bigint = $2`, KindBotTrain, player.ID).Scan(&queued); err != nil {
		t.Fatal(err)
	}
	if queued != 1 {
		t.Fatalf("queued %d training jobs, want 1", queued)
	}
	// A second delivery of the same job must not queue a second training run.
	if err := svc.handleBotFetch(ctx, queue.Job{Payload: payload, Attempts: 2, MaxAttempts: 3}); err != nil {
		t.Fatal(err)
	}
	_ = pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind = $1 AND (payload->>'playerId')::bigint = $2`, KindBotTrain, player.ID).Scan(&queued)
	if queued != 1 {
		t.Fatalf("after redelivery: %d training jobs, want 1", queued)
	}
}

func TestBotFetchStopsOnInsertFailure(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "target")
	if err != nil {
		t.Fatal(err)
	}
	broken := game(1, "target", "a", "1-0", "not-a-move")
	f := &fakeFetcher{games: []sources.Game{broken}}
	svc := &Service{Store: store.New(pool), Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: f}, Log: testutil.Logger()}
	body, _ := json.Marshal(BotPayload{PlayerID: player.ID, TimeClass: "rapid", FullHistory: true})
	if err := svc.handleBotFetch(ctx, queue.Job{ID: 91, Payload: body}); err == nil {
		t.Fatal("insert failure must stop training")
	}
	var queued int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind='ml.bot'`).Scan(&queued); err != nil {
		t.Fatal(err)
	}
	if queued != 0 {
		t.Fatal("training queued after failed persistence")
	}
	var complete bool
	if err := pool.QueryRow(ctx, `SELECT complete FROM bot_fetch_runs WHERE job_id=91`).Scan(&complete); err != nil {
		t.Fatal(err)
	}
	if complete {
		t.Fatal("failed fetch claimed complete coverage")
	}
}

func TestFullHistoryCoverageCountsPersistedGamesAcrossRetry(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "target")
	if err != nil {
		t.Fatal(err)
	}
	f := &fakeFetcher{games: []sources.Game{game(1, "target", "a", "1-0", "e4", "e5"), game(2, "target", "b", "1-0", "invalid")}}
	svc := &Service{Store: store.New(pool), Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: f}, Log: testutil.Logger()}
	body, _ := json.Marshal(BotPayload{PlayerID: player.ID, TimeClass: "blitz", FullHistory: true})
	job := queue.Job{ID: 99, Payload: body}
	if err := svc.handleBotFetch(ctx, job); err == nil {
		t.Fatal("expected failed second game")
	}
	coverage, err := svc.Store.BotCoverage(ctx, player.ID, "blitz")
	if err != nil || coverage.Complete || coverage.FetchedGames != 1 || coverage.NewGames != 1 {
		t.Fatalf("partial coverage: %+v %v", coverage, err)
	}
	f.games[1] = game(2, "target", "b", "1-0", "d4", "d5")
	if err := svc.handleBotFetch(ctx, job); err != nil {
		t.Fatal(err)
	}
	coverage, err = svc.Store.BotCoverage(ctx, player.ID, "blitz")
	if err != nil || !coverage.Complete || !coverage.FullHistory || coverage.FetchedGames != 2 || coverage.NewGames != 2 {
		t.Fatalf("complete coverage: %+v %v", coverage, err)
	}
	if !f.calls[0].AllHistory || !f.calls[1].AllHistory {
		t.Fatal("full history option lost")
	}
	if _, err := pool.Exec(ctx, `UPDATE jobs SET status='done' WHERE kind='ml.bot'`); err != nil {
		t.Fatal(err)
	}
	if err := svc.handleBotFetch(ctx, job); err != nil {
		t.Fatal(err)
	}
	var count int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind='ml.bot'`).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 1 {
		t.Fatalf("redelivery retrained completed fetch: %d", count)
	}
}
