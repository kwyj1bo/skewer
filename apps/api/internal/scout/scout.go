// Package scout runs the scouting pipeline as queue jobs:
//
//	scout.fetch    fetch new games from the platform (incremental), store them
//	scout.analyse  evaluate every position (cache first, Stockfish for misses),
//	               judge the player's moves and write the report snapshot
//
// Both handlers are idempotent, as the at-least-once queue requires.
package scout

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"sync/atomic"
	"time"

	"github.com/jackc/pgx/v5"
	"golang.org/x/sync/errgroup"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/report"
	"github.com/kwyj1bo/skewer/apps/api/internal/resilience"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

const (
	KindFetch   = "scout.fetch"
	KindAnalyse = "scout.analyse"
	// KindPatterns is handled by the Python ML worker; it adds mistake
	// clusters to a finished report.
	KindPatterns = "ml.patterns"
	// KindWatchDiff tells followers of the player what changed (package watch).
	KindWatchDiff = "watch.diff"
)

type Payload struct {
	ScoutID string `json:"scoutId"`
}

type Service struct {
	Store    *store.Store
	Fetchers map[string]sources.Fetcher
	Engines  *engine.Pool
	Depth    int
	Log      *slog.Logger
	Now      func() time.Time
	// BotGames is how many games bot.fetch downloads before training a bot.
	BotGames int
	// Deep re-checks the reported mistakes deeper and builds puzzles (nil = off).
	Deep *Deep
}

func (s *Service) Handlers() map[string]queue.Handler {
	return map[string]queue.Handler{
		KindFetch:    s.handleFetch,
		KindAnalyse:  s.handleAnalyse,
		KindBotFetch: s.handleBotFetch,
		KindDeep:     s.handleDeep,
	}
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now()
	}
	return time.Now()
}

func decode(job queue.Job) (Payload, error) {
	var p Payload
	if err := json.Unmarshal(job.Payload, &p); err != nil || p.ScoutID == "" {
		return p, queue.Permanent(fmt.Errorf("bad payload: %s", job.Payload))
	}
	return p, nil
}

// userFacing turns upstream errors into messages a player understands.
func userFacing(platform string, err error) string {
	var se *resilience.StatusError
	if errors.As(err, &se) && se.Code == 404 {
		return fmt.Sprintf("No %s player with that username.", platformName(platform))
	}
	if errors.Is(err, resilience.ErrCircuitOpen) {
		return fmt.Sprintf("%s is not responding right now. Try again in a minute.", platformName(platform))
	}
	return "Could not fetch games: " + err.Error()
}

func platformName(p string) string {
	switch p {
	case sources.PlatformChessCom:
		return "Chess.com"
	case sources.PlatformLichess:
		return "Lichess"
	}
	return "uploaded"
}

func (s *Service) handleFetch(ctx context.Context, job queue.Job) error {
	p, err := decode(job)
	if err != nil {
		return err
	}
	sc, err := s.Store.Scout(ctx, p.ScoutID)
	if errors.Is(err, store.ErrNotFound) {
		return queue.Permanent(err)
	} else if err != nil {
		return err
	}
	if sc.Status == "done" || sc.Status == "failed" {
		return nil // already finished by an earlier delivery
	}
	player, err := s.Store.PlayerByID(ctx, sc.PlayerID)
	if err != nil {
		return err
	}
	pool := s.Store.Pool
	if err := store.UpdateScout(ctx, pool, sc.ID, "fetching", 0.02, "Fetching games"); err != nil {
		return err
	}

	fetcher := s.Fetchers[player.Platform]
	if fetcher != nil {
		if ratings, err := fetcher.CurrentRatings(ctx, player.Username); err == nil {
			_ = s.Store.SetRatings(ctx, player.ID, ratings)
		} else {
			var se *resilience.StatusError
			if errors.As(err, &se) && se.Code == 404 {
				_ = store.FailScout(ctx, pool, sc.ID, userFacing(player.Platform, err))
				return nil
			}
		}
		// Incremental fetch: if enough games of this class are stored, only
		// ask for games newer than the watermark.
		newest, have, err := s.Store.FetchWatermark(ctx, player.ID, sc.TimeClass)
		if err != nil {
			return err
		}
		opt := sources.FetchOptions{TimeClass: sc.TimeClass, Max: sc.MaxGames}
		if have >= sc.MaxGames && !newest.IsZero() {
			opt.Since = newest
		}
		var fetched, added atomic.Int64
		var maxPlayed time.Time
		err = fetcher.FetchGames(ctx, player.Username, opt, func(g sources.Game) error {
			fetched.Add(1)
			if g.PlayedAt.After(maxPlayed) {
				maxPlayed = g.PlayedAt
			}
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
				metrics.GamesIngested.WithLabelValues(g.Platform).Inc()
			}
			if n := fetched.Load(); n%10 == 0 {
				frac := 0.02 + 0.28*float64(n)/float64(sc.MaxGames)
				_ = store.UpdateScout(ctx, pool, sc.ID, "fetching", frac, fmt.Sprintf("Fetched %d games", n))
			}
			return nil
		})
		if err != nil {
			if ctx.Err() != nil {
				return err
			}
			var se *resilience.StatusError
			if (errors.As(err, &se) && se.Code < 500 && se.Code != 429) || job.Attempts >= job.MaxAttempts {
				_ = store.FailScout(ctx, pool, sc.ID, userFacing(player.Platform, err))
				return nil
			}
			_ = store.UpdateScout(ctx, pool, sc.ID, "fetching", 0.02, "Upstream error, retrying shortly")
			return err
		}
		if !maxPlayed.IsZero() {
			if err := s.Store.SetWatermark(ctx, player.ID, sc.TimeClass, maxPlayed); err != nil {
				return err
			}
		}
		s.Log.Info("fetched games", "scout", sc.ID, "player", player.Username, "fetched", fetched.Load(), "new", added.Load())
	}

	// Hand over to analysis in the same transaction as the status change.
	return s.Store.InTx(ctx, func(tx pgx.Tx) error {
		if err := store.UpdateScout(ctx, tx, sc.ID, "analysing", 0.3, "Analysing positions"); err != nil {
			return err
		}
		_, err := queue.Enqueue(ctx, tx, KindAnalyse, Payload{ScoutID: sc.ID}, queue.Options{Priority: 50, DedupeKey: KindAnalyse + ":" + sc.ID})
		return err
	})
}

func (s *Service) handleAnalyse(ctx context.Context, job queue.Job) error {
	p, err := decode(job)
	if err != nil {
		return err
	}
	sc, err := s.Store.Scout(ctx, p.ScoutID)
	if errors.Is(err, store.ErrNotFound) {
		return queue.Permanent(err)
	} else if err != nil {
		return err
	}
	if sc.Status == "done" || sc.Status == "failed" {
		return nil
	}
	player, err := s.Store.PlayerByID(ctx, sc.PlayerID)
	if err != nil {
		return err
	}
	pool := s.Store.Pool
	games, err := s.Store.RecentGames(ctx, player.ID, sc.TimeClass, sc.MaxGames)
	if err != nil {
		return err
	}
	if len(games) == 0 {
		_ = store.FailScout(ctx, pool, sc.ID, "No finished standard games found for these filters.")
		return nil
	}

	// Every position in every game needs an eval.
	need := map[int64]bool{}
	for _, g := range games {
		for _, m := range g.Moves {
			need[m.HashBefore] = true
			need[m.HashAfter] = true
		}
	}
	hashes := make([]int64, 0, len(need))
	for h := range need {
		hashes = append(hashes, h)
	}
	cached, err := s.Store.Evals(ctx, hashes, s.Depth)
	if err != nil {
		return err
	}
	fens, err := s.Store.FENs(ctx, hashes)
	if err != nil {
		return err
	}
	evals := make(map[int64]chessx.Eval, len(hashes))
	best := map[int64]string{}
	var missing []int64
	for _, h := range hashes {
		if e, ok := cached[h]; ok {
			evals[h] = e.Eval
			if e.BestMove != "" {
				best[h] = e.BestMove
			}
			metrics.EvalCache.WithLabelValues("db", "hit").Inc()
		} else {
			missing = append(missing, h)
			metrics.EvalCache.WithLabelValues("db", "miss").Inc()
		}
	}
	s.Log.Info("analysing", "scout", sc.ID, "positions", len(hashes), "cached", len(hashes)-len(missing))

	var mu sync.Mutex
	if err := s.evaluate(ctx, sc.ID, missing, fens, 0.3, 0.9, func(h int64, e store.StoredEval) {
		mu.Lock()
		evals[h] = e.Eval
		if e.BestMove != "" {
			best[h] = e.BestMove
		}
		mu.Unlock()
	}); err != nil {
		return err
	}

	res := report.Build(report.Input{Player: player, TimeClass: sc.TimeClass, MaxGames: sc.MaxGames, Games: games,
		Evals: evals, BestMoves: best, FENs: fens, Now: s.now().UTC()})

	// Mistakes judged from Lichess evals have no best move yet: fill those
	// few with a short search so every card can show the better move.
	var noBest []int64
	for _, m := range res.Report.Mistakes {
		if m.BestUCI == "" {
			var h int64
			fmt.Sscan(m.Hash, &h)
			noBest = append(noBest, h)
		}
	}
	if len(noBest) > 0 {
		_ = s.evaluate(ctx, sc.ID, noBest, fens, 0.9, 0.95, func(h int64, e store.StoredEval) {
			mu.Lock()
			best[h] = e.BestMove
			mu.Unlock()
		})
		res = report.Build(report.Input{Player: player, TimeClass: sc.TimeClass, MaxGames: sc.MaxGames, Games: games,
			Evals: evals, BestMoves: best, FENs: fens, Now: s.now().UTC()})
	}

	// Engine failures are logged and skipped above; a report that scored
	// too few moves would look complete while saying little, so it fails
	// instead (the job is not retried: the user can start a new scout).
	if r := res.Report; r.PlayerMoves > 0 && r.ScoredMoves*2 < r.PlayerMoves {
		s.Log.Warn("engine coverage too low", "scout", sc.ID, "scored", r.ScoredMoves, "moves", r.PlayerMoves)
		return store.FailScout(ctx, pool, sc.ID, fmt.Sprintf("The engine scored only %d of %d moves. Please try again.", r.ScoredMoves, r.PlayerMoves))
	}

	gameIDs := make([]int64, len(games))
	for i, g := range games {
		gameIDs[i] = g.ID
	}
	if err := s.Store.ReplaceMistakes(ctx, player.ID, gameIDs, res.Mistakes); err != nil {
		return err
	}
	body, err := json.Marshal(res.Report)
	if err != nil {
		return queue.Permanent(err)
	}
	upTo := games[0].PlayedAt
	return s.Store.InTx(ctx, func(tx pgx.Tx) error {
		if err := store.FinishScout(ctx, tx, sc.ID, body, &upTo, gameIDs); err != nil {
			return err
		}
		// Deep check of the reported mistakes and training puzzles (deep.go).
		if _, err := EnqueueDeep(ctx, tx, sc.ID); err != nil {
			return err
		}
		// Pattern clustering runs in the Python worker when it is deployed;
		// the report is complete without it.
		if _, err := queue.Enqueue(ctx, tx, KindPatterns, Payload{ScoutID: sc.ID}, queue.Options{Priority: 120, DedupeKey: KindPatterns + ":" + sc.ID, MaxAttempts: 3}); err != nil {
			return err
		}
		// Every scouted player gets a personal bot by default: download more
		// of their games and train in the background, unless one was trained
		// in the last week. The practice board shows the time left.
		botTimeClass := sc.TimeClass
		if botTimeClass == "" {
			botTimeClass = "all"
		}
		var fresh bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM bot_models WHERE player_id = $1 AND time_class=$2 AND metrics->>'historyScope'='full_public' AND metrics->'coverage'->>'complete'='true' AND created_at > now() - interval '7 days')`, player.ID, botTimeClass).Scan(&fresh); err != nil {
			return err
		}
		if !fresh {
			if _, err := queue.Enqueue(ctx, tx, KindBotFetch, BotPayload{PlayerID: player.ID, TimeClass: botTimeClass, FullHistory: true},
				queue.Options{Priority: 130, DedupeKey: fmt.Sprintf("%s:%d:%s:true", KindBotFetch, player.ID, botTimeClass), MaxAttempts: 3}); err != nil {
				return err
			}
		}
		// Followers hear about the change in the same transaction that
		// finishes the scout: no event is lost between the two writes.
		var watched bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM watchlist WHERE player_id = $1)`, player.ID).Scan(&watched); err != nil {
			return err
		}
		if watched {
			_, err := queue.Enqueue(ctx, tx, KindWatchDiff, Payload{ScoutID: sc.ID}, queue.Options{Priority: 150, DedupeKey: KindWatchDiff + ":" + sc.ID, MaxAttempts: 5})
			return err
		}
		return nil
	})
}

// evaluate runs Stockfish on the hashes in parallel (one goroutine per batch
// engine), caching each result and reporting progress between lo and hi.
func (s *Service) evaluate(ctx context.Context, scoutID string, hashes []int64, fens map[int64]string, lo, hi float64, done func(int64, store.StoredEval)) error {
	if len(hashes) == 0 {
		return nil
	}
	work := make(chan int64)
	var finished atomic.Int64
	g, gctx := errgroup.WithContext(ctx)
	for i := 0; i < s.Engines.Size(); i++ {
		g.Go(func() error {
			for h := range work {
				fen, ok := fens[h]
				if !ok {
					continue
				}
				e, err := s.evalOne(gctx, h, fen)
				if err != nil {
					if gctx.Err() != nil {
						return gctx.Err()
					}
					s.Log.Warn("engine eval failed", "hash", h, "err", err)
					continue
				}
				done(h, e)
				if n := finished.Add(1); n%100 == 0 || int(n) == len(hashes) {
					frac := lo + (hi-lo)*float64(n)/float64(len(hashes))
					_ = store.UpdateScout(gctx, s.Store.Pool, scoutID, "analysing", frac, fmt.Sprintf("Analysed %d of %d new positions", n, len(hashes)))
				}
			}
			return nil
		})
	}
	g.Go(func() error {
		defer close(work)
		for _, h := range hashes {
			select {
			case work <- h:
			case <-gctx.Done():
				return gctx.Err()
			}
		}
		return nil
	})
	return g.Wait()
}

// evalOne scores one position. Positions with no legal moves are scored
// directly (mate or stalemate) without the engine.
func (s *Service) evalOne(ctx context.Context, h int64, fen string) (store.StoredEval, error) {
	pos, err := chessx.ParseFEN(fen)
	if err != nil {
		return store.StoredEval{}, err
	}
	if len(pos.ValidMoves()) == 0 {
		e := store.StoredEval{Depth: 99, Source: "stockfish"}
		if pos.Status().String() == "Checkmate" {
			if pos.Turn().String() == "w" {
				e.Eval.CP = -1000
			} else {
				e.Eval.CP = 1000
			}
		}
		return e, s.Store.PutEval(ctx, h, e)
	}
	lines, err := s.Engines.Analyse(ctx, fen, engine.Limits{Depth: s.Depth})
	if err != nil {
		return store.StoredEval{}, err
	}
	if len(lines) == 0 {
		return store.StoredEval{}, fmt.Errorf("no engine output")
	}
	e := store.StoredEval{Eval: lines[0].Eval, Depth: lines[0].Depth, BestMove: lines[0].Move, PV: lines[0].PV, Source: "stockfish"}
	if e.Depth < s.Depth {
		e.Depth = s.Depth
	}
	return e, s.Store.PutEval(ctx, h, e)
}

// FailOnDead marks the scout failed when its fetch or analysis job is
// dead-lettered, so the user sees an error instead of a progress bar that
// never moves. Other job kinds only enrich a finished report.
func FailOnDead(ctx context.Context, st *store.Store, log *slog.Logger, job queue.Job, cause error) {
	if job.Kind != KindFetch && job.Kind != KindAnalyse {
		return
	}
	p, err := decode(job)
	if err != nil {
		return
	}
	sc, err := st.Scout(ctx, p.ScoutID)
	if err != nil || sc.Status == "done" || sc.Status == "failed" {
		return
	}
	log.Error("scout failed: job dead", "scout", p.ScoutID, "kind", job.Kind, "err", cause)
	_ = store.FailScout(ctx, st.Pool, p.ScoutID, "Something went wrong while building the report. Please try again.")
}
