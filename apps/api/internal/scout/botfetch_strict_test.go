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

func TestFullHistoryRejectsUnstoredOrTruncatedGames(t *testing.T) {
	for _, tc := range []struct {
		name, result string
		sans         []string
		seedPrefix   bool
	}{
		{name: "unknown result", result: "*", sans: []string{"e4", "e5"}},
		{name: "invalid third ply", result: "1-0", sans: []string{"e4", "e5", "invalid"}},
		{name: "stored truncated prefix", result: "1-0", sans: []string{"e4", "e5", "Nf3"}, seedPrefix: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			pool := testutil.DB(t)
			ctx := context.Background()
			player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "target")
			if err != nil {
				t.Fatal(err)
			}
			f := &fakeFetcher{games: []sources.Game{game(1, "target", "other", tc.result, tc.sans...)}}
			svc := &Service{Store: store.New(pool), Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: f}, Log: testutil.Logger()}
			if tc.seedPrefix {
				f.games[0] = game(1, "target", "other", "1-0", "e4", "e5", "invalid")
				body, _ := json.Marshal(BotPayload{PlayerID: player.ID, TimeClass: "blitz"})
				if err := svc.handleBotFetch(ctx, queue.Job{ID: 50, Payload: body}); err != nil {
					t.Fatal(err)
				}
				f.games[0] = game(1, "target", "other", tc.result, tc.sans...)
			}
			body, _ := json.Marshal(BotPayload{PlayerID: player.ID, TimeClass: "blitz", FullHistory: true})
			if err := svc.handleBotFetch(ctx, queue.Job{ID: 100, Payload: body}); err == nil {
				t.Fatal("full history accepted a rejected or truncated game")
			}
			c, err := svc.Store.BotCoverage(ctx, player.ID, "blitz")
			if err != nil || c.Complete || c.FetchedGames != 0 || c.NewGames != 0 {
				t.Fatalf("false coverage: %+v %v", c, err)
			}
			var count int
			if err := pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind='ml.bot' AND payload->>'fetchJobId'='100'`).Scan(&count); err != nil {
				t.Fatal(err)
			}
			if count != 0 {
				t.Fatal("queued training with incomplete games")
			}
		})
	}
}

func TestEveryCompletedFetchGenerationQueuesTraining(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "target")
	if err != nil {
		t.Fatal(err)
	}
	f := &fakeFetcher{games: []sources.Game{game(1, "target", "other", "1-0", "e4", "e5")}}
	svc := &Service{Store: store.New(pool), Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: f}, Log: testutil.Logger()}
	body, _ := json.Marshal(BotPayload{PlayerID: player.ID, TimeClass: "blitz", FullHistory: true})
	for _, id := range []int64{100, 101} {
		if err := svc.handleBotFetch(ctx, queue.Job{ID: id, Payload: body}); err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, `UPDATE jobs SET status='running' WHERE kind='ml.bot'`); err != nil {
			t.Fatal(err)
		}
	}
	var count int
	if err := pool.QueryRow(ctx, `SELECT count(DISTINCT payload->>'fetchJobId') FROM jobs WHERE kind='ml.bot'`).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 2 {
		t.Fatalf("completed fetch generations queued %d training jobs, want 2", count)
	}
}
