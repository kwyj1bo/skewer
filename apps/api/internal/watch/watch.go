package watch

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/report"
	"github.com/kwyj1bo/skewer/apps/api/internal/scout"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

// Service runs the daily re-scout and the per-scout diff.
type Service struct {
	Pool *pgxpool.Pool
	Log  *slog.Logger
	// Hour (UTC) after which the daily run may start.
	Hour int
}

func (s *Service) Handlers() map[string]queue.Handler {
	return map[string]queue.Handler{scout.KindWatchDiff: s.handleDiff}
}

// Run ticks every interval until ctx ends. Ticks are cheap: the run itself
// happens at most once per day, however many workers tick.
func (s *Service) Run(ctx context.Context, every time.Duration) {
	t := time.NewTicker(every)
	defer t.Stop()
	for {
		if n, err := s.Tick(ctx, time.Now().UTC()); err != nil {
			s.Log.Warn("watchlist tick", "err", err)
		} else if n > 0 {
			s.Log.Info("watchlist run", "scouts", n)
		}
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		}
	}
}

// Tick starts today's run if it is due and has not run yet. It returns the
// number of scouts started. The run record, the scouts and their jobs are
// written in one transaction, so a crash leaves either all or none.
func (s *Service) Tick(ctx context.Context, now time.Time) (int, error) {
	if now.Hour() < s.Hour {
		return 0, nil
	}
	started := 0
	err := pgx.BeginFunc(ctx, s.Pool, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO scheduler_runs (name, slot) VALUES ('watchlist', $1) ON CONFLICT DO NOTHING`, now.Format("2006-01-02"))
		if err != nil || tag.RowsAffected() == 0 {
			return err
		}
		rows, err := tx.Query(ctx, `SELECT player_id, time_class, max(max_games) FROM watchlist GROUP BY player_id, time_class`)
		if err != nil {
			return err
		}
		type target struct {
			player    int64
			timeClass string
			maxGames  int
		}
		targets, err := pgx.CollectRows(rows, func(r pgx.CollectableRow) (target, error) {
			var t target
			return t, r.Scan(&t.player, &t.timeClass, &t.maxGames)
		})
		if err != nil {
			return err
		}
		for _, t := range targets {
			sc, err := store.CreateScout(ctx, tx, t.player, t.timeClass, t.maxGames, nil)
			if err != nil {
				return err
			}
			// Low priority: interactive scouts go first.
			if _, err := queue.Enqueue(ctx, tx, scout.KindFetch, scout.Payload{ScoutID: sc.ID},
				queue.Options{Priority: 200, DedupeKey: scout.KindFetch + ":" + sc.ID}); err != nil {
				return err
			}
			started++
		}
		return nil
	})
	return started, err
}

// handleDiff compares a finished scout with the previous finished scout of
// the same player and time class, and notifies each follower. Idempotent:
// notifications are unique per (user, scout).
func (s *Service) handleDiff(ctx context.Context, job queue.Job) error {
	var p scout.Payload
	if err := json.Unmarshal(job.Payload, &p); err != nil {
		return queue.Permanent(err)
	}
	var playerID int64
	var timeClass string
	var curBody []byte
	err := s.Pool.QueryRow(ctx, `SELECT player_id, time_class, report FROM scouts WHERE id = $1 AND status = 'done'`, p.ScoutID).
		Scan(&playerID, &timeClass, &curBody)
	if errors.Is(err, pgx.ErrNoRows) {
		return queue.Permanent(fmt.Errorf("scout %s is not done", p.ScoutID))
	} else if err != nil {
		return err
	}
	var oldBody []byte
	var oldUpTo *time.Time
	err = s.Pool.QueryRow(ctx, `SELECT report, games_up_to FROM scouts
		WHERE player_id = $1 AND time_class = $2 AND status = 'done' AND id <> $3 AND finished_at < (SELECT finished_at FROM scouts WHERE id = $3)
		ORDER BY finished_at DESC LIMIT 1`, playerID, timeClass, p.ScoutID).Scan(&oldBody, &oldUpTo)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil // first report: nothing to compare with
	} else if err != nil {
		return err
	}
	var old, cur report.Report
	if err := json.Unmarshal(oldBody, &old); err != nil {
		return queue.Permanent(err)
	}
	if err := json.Unmarshal(curBody, &cur); err != nil {
		return queue.Permanent(err)
	}
	newGames := 0
	if oldUpTo != nil {
		q := `SELECT count(*) FROM games WHERE (white_id = $1 OR black_id = $1) AND played_at > $2`
		args := []any{playerID, *oldUpTo}
		if timeClass != "all" {
			q += ` AND time_class = $3`
			args = append(args, timeClass)
		}
		if err := s.Pool.QueryRow(ctx, q, args...).Scan(&newGames); err != nil {
			return err
		}
	}
	changes := Diff(old, cur, newGames)
	if len(changes) == 0 {
		return nil
	}
	body, _ := json.Marshal(changes)
	_, err = s.Pool.Exec(ctx, `INSERT INTO notifications (user_id, player_id, scout_id, changes)
		SELECT user_id, player_id, $2, $3 FROM watchlist WHERE player_id = $1 AND time_class = $4
		ON CONFLICT (user_id, scout_id) DO NOTHING`, playerID, p.ScoutID, body, timeClass)
	return err
}
