package scout

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/resilience"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

// Training a personal bot is two jobs. bot.fetch downloads many of the
// player's games (stored with every move and clock, but not analysed by the
// engine, so it is cheap), then queues ml.bot, which the Python ML worker
// runs to fine-tune the bot on those moves.
const (
	KindBotFetch = "bot.fetch"
	KindBotTrain = "ml.bot"
)

// DefaultBotGames is how many games bot.fetch asks for when not configured.
const DefaultBotGames = 2000

// BotPayload is the payload of bot.fetch and ml.bot jobs.
type BotPayload struct {
	PlayerID    int64  `json:"playerId"`
	TimeClass   string `json:"timeClass"`
	FullHistory bool   `json:"fullHistory"`
	FetchJobID  int64  `json:"fetchJobId,omitempty"`
	ModelFamily string `json:"modelFamily,omitempty"`
}

func (s *Service) handleBotFetch(ctx context.Context, job queue.Job) error {
	var p BotPayload
	if err := json.Unmarshal(job.Payload, &p); err != nil || p.PlayerID == 0 {
		return queue.Permanent(fmt.Errorf("bad payload: %s", job.Payload))
	}
	player, err := s.Store.PlayerByID(ctx, p.PlayerID)
	if errors.Is(err, store.ErrNotFound) {
		return queue.Permanent(err)
	} else if err != nil {
		return err
	}
	limit := s.BotGames
	if limit <= 0 {
		limit = DefaultBotGames
	}
	f := s.Fetchers[player.Platform]
	if f == nil {
		return queue.Permanent(fmt.Errorf("unsupported platform %s", player.Platform))
	}
	if p.TimeClass == "" {
		p.TimeClass = "all"
	}
	p.FetchJobID = job.ID
	var cursor string
	var complete bool
	err = s.Store.Pool.QueryRow(ctx, `INSERT INTO bot_fetch_runs(job_id, player_id, time_class, full_history)
        VALUES ($1,$2,$3,$4) ON CONFLICT(job_id) DO UPDATE SET job_id = excluded.job_id
        RETURNING cursor, complete`, job.ID, p.PlayerID, p.TimeClass, p.FullHistory).Scan(&cursor, &complete)
	if err != nil {
		return err
	}
	if complete {
		return nil
	}
	started := time.Now()
	opt := sources.FetchOptions{TimeClass: p.TimeClass, Max: limit, AllHistory: p.FullHistory}
	if p.FullHistory {
		opt.Cursor = cursor
		opt.Checkpoint = func(cursor string) error {
			err := s.Store.InTx(ctx, func(tx pgx.Tx) error {
				if err := checkBotClaim(ctx, tx, job); err != nil {
					return err
				}
				_, err := tx.Exec(ctx, `UPDATE bot_fetch_runs SET cursor=$2, updated_at=now() WHERE job_id=$1`, job.ID, cursor)
				return err
			})
			if err != nil {
				return err
			}
			if time.Since(started) >= 2*time.Minute {
				return queue.ErrYield
			}
			return nil
		}
	}
	if !complete {
		err = f.FetchGames(ctx, player.Username, opt, func(g sources.Game) error {
			return s.Store.InTx(ctx, func(tx pgx.Tx) error {
				if err := checkBotClaim(ctx, tx, job); err != nil {
					return err
				}
				insert := store.InsertGame
				if p.FullHistory {
					insert = store.InsertGameStrict
				}
				id, inserted, err := insert(ctx, tx, g)
				if err == nil && p.FullHistory && id == 0 {
					err = fmt.Errorf("game was not persisted")
				}
				if err != nil {
					return fmt.Errorf("persist game %s: %w", g.ExternalID, err)
				}
				tag, err := tx.Exec(ctx, `INSERT INTO bot_fetch_seen(job_id,external_id) VALUES($1,$2) ON CONFLICT DO NOTHING`, job.ID, g.ExternalID)
				if err != nil {
					return err
				}
				added := 0
				if inserted {
					added = 1
				}
				_, err = tx.Exec(ctx, `UPDATE bot_fetch_runs SET fetched_games=fetched_games+$2, new_games=new_games+$3, updated_at=now() WHERE job_id=$1`, job.ID, tag.RowsAffected(), added)
				return err
			})
		})
		if err != nil {
			var se *resilience.StatusError
			if ctx.Err() == nil && errors.As(err, &se) && se.Code == 404 {
				return queue.Permanent(err)
			}
			return err
		}
		if err := ctx.Err(); err != nil {
			return err
		}
	}

	return s.Store.InTx(ctx, func(tx pgx.Tx) error {
		if err := checkBotClaim(ctx, tx, job); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `UPDATE bot_fetch_runs SET complete=true, updated_at=now() WHERE job_id=$1`, job.ID); err != nil {
			return err
		}
		_, err := queue.Enqueue(ctx, tx, KindBotTrain, p, queue.Options{
			Priority: 60, DedupeKey: fmt.Sprintf("%s:%d:%s:%t:%d", KindBotTrain, p.PlayerID, p.TimeClass, p.FullHistory, p.FetchJobID), MaxAttempts: 2})
		return err
	})
}

// Lock the claim until progress commits, so a replaced worker cannot advance it.
func checkBotClaim(ctx context.Context, tx pgx.Tx, job queue.Job) error {
	if job.Claim == "" {
		return nil
	}
	var claim string
	if err := tx.QueryRow(ctx, `SELECT claim::text FROM jobs WHERE id=$1 AND status='running' FOR UPDATE`, job.ID).Scan(&claim); err != nil {
		return err
	}
	if claim != job.Claim {
		return fmt.Errorf("bot fetch lost job claim")
	}
	return nil
}
