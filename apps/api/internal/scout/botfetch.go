package scout

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sync/atomic"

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
	PlayerID  int64  `json:"playerId"`
	TimeClass string `json:"timeClass"`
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
	if f := s.Fetchers[player.Platform]; f != nil {
		var fetched, added atomic.Int64
		err := f.FetchGames(ctx, player.Username, sources.FetchOptions{TimeClass: p.TimeClass, Max: limit}, func(g sources.Game) error {
			fetched.Add(1)
			var inserted bool
			err := s.Store.InTx(ctx, func(tx pgx.Tx) error {
				var err error
				_, inserted, err = store.InsertGame(ctx, tx, g)
				return err
			})
			if err != nil {
				s.Log.Warn("skip game", "platform", g.Platform, "id", g.ExternalID, "err", err)
				return nil
			}
			if inserted {
				added.Add(1)
			}
			return nil
		})
		if err != nil {
			var se *resilience.StatusError
			if ctx.Err() == nil && errors.As(err, &se) && se.Code == 404 {
				return queue.Permanent(err)
			}
			return err
		}
		s.Log.Info("bot games fetched", "player", player.Username, "timeClass", p.TimeClass, "fetched", fetched.Load(), "new", added.Load())
	}
	return s.Store.InTx(ctx, func(tx pgx.Tx) error {
		_, err := queue.Enqueue(ctx, tx, KindBotTrain, p, queue.Options{
			Priority: 60, DedupeKey: fmt.Sprintf("%s:%d", KindBotTrain, p.PlayerID), MaxAttempts: 2})
		return err
	})
}
