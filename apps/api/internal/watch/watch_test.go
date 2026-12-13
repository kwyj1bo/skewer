package watch

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/report"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
)

func TestTickOncePerDayAndDiffNotifiesOnce(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	svc := &Service{Pool: pool, Log: testutil.Logger(), Hour: 2}

	p, err := store.UpsertPlayer(ctx, pool, "lichess", "target")
	if err != nil {
		t.Fatal(err)
	}
	opp, _ := store.UpsertPlayer(ctx, pool, "lichess", "someone")
	var uid int64
	if err := pool.QueryRow(ctx, `INSERT INTO users (lichess_id, lichess_username) VALUES ('me', 'me') RETURNING id`).Scan(&uid); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO watchlist (user_id, player_id) VALUES ($1, $2)`, uid, p.ID); err != nil {
		t.Fatal(err)
	}

	day := time.Date(2026, 12, 11, 1, 0, 0, 0, time.UTC)
	if n, _ := svc.Tick(ctx, day); n != 0 {
		t.Fatalf("before the hour: started %d", n)
	}
	if n, err := svc.Tick(ctx, day.Add(2*time.Hour)); err != nil || n != 1 {
		t.Fatalf("first tick: %d %v", n, err)
	}
	if n, _ := svc.Tick(ctx, day.Add(5*time.Hour)); n != 0 {
		t.Fatalf("second tick the same day must not run again, started %d", n)
	}
	var fetches int
	_ = pool.QueryRow(ctx, `SELECT count(*) FROM jobs WHERE kind = 'scout.fetch'`).Scan(&fetches)
	if fetches != 1 {
		t.Fatalf("want 1 fetch job, got %d", fetches)
	}

	// Two finished scouts: the old one up to 1 Dec, the new one with 25 games since.
	mk := func(first string, upTo time.Time, finished time.Time) string {
		r := report.Report{Repertoire: report.Repertoire{FirstMoveAsWhite: []report.MoveShare{{Move: first, Games: 30, Share: 0.7}}}}
		body, _ := json.Marshal(r)
		var id string
		if err := pool.QueryRow(ctx, `INSERT INTO scouts (player_id, time_class, max_games, status, report, games_up_to, finished_at)
			VALUES ($1, 'all', 100, 'done', $2, $3, $4) RETURNING id::text`, p.ID, body, upTo, finished).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	old := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	mk("e4", old, old)
	cur := mk("d4", old.Add(240*time.Hour), old.Add(240*time.Hour))
	for i := 0; i < 25; i++ {
		if _, err := pool.Exec(ctx, `INSERT INTO games (platform, external_id, rated, time_class, played_at, white_id, black_id, result, eco, opening, plies, moves_san)
			VALUES ('lichess', $1, true, 'blitz', $2, $3, $4, '1-0', 'D00', 'Queen''s Pawn', 1, 'd4')`,
			"g"+string(rune('a'+i)), old.Add(time.Duration(i+1)*time.Hour), p.ID, opp.ID); err != nil {
			t.Fatal(err)
		}
	}
	payload, _ := json.Marshal(map[string]string{"scoutId": cur})
	for i := 0; i < 2; i++ { // at-least-once delivery: run it twice
		if err := svc.handleDiff(ctx, queue.Job{Payload: payload}); err != nil {
			t.Fatal(err)
		}
	}
	var n int
	var changes []Change
	var raw []byte
	if err := pool.QueryRow(ctx, `SELECT count(*), max(changes::text)::jsonb FROM notifications WHERE user_id = $1`, uid).Scan(&n, &raw); err != nil {
		t.Fatal(err)
	}
	_ = json.Unmarshal(raw, &changes)
	if n != 1 || len(changes) < 2 || changes[1].Text != "Main first move as White changed from e4 to d4 (70% of games now)." {
		t.Fatalf("want one notification with the repertoire change, got %d %+v", n, changes)
	}
}
