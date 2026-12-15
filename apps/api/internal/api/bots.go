package api

import (
	"errors"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/scout"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

// KindBot is handled by the Python ML worker (ml/skewer_ml/bot.py).
const KindBot = "ml.bot"

// BaseModelFor picks the base network for a player's rating band. Chess.com
// ratings are shifted +300 to a Lichess-like scale (a rough mapping). Must
// match band_for/lichess_equivalent in ml/skewer_ml/bot.py.
func BaseModelFor(platform string, ratings map[string]int, timeClass string) string {
	r, ok := 0, false
	for _, tc := range []string{timeClass, "blitz", "rapid", "classical", "bullet"} {
		if v, has := ratings[tc]; tc != "" && has {
			r, ok = v, true
			break
		}
	}
	if ok && platform == "chesscom" {
		r += 300
	}
	switch {
	case !ok || r < 1450:
		return "base-1100"
	case r < 1850:
		return "base-1500"
	default:
		return "base-1900"
	}
}

func (s *Server) playerFromPath(w http.ResponseWriter, r *http.Request) (store.Player, bool) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad player id")
		return store.Player{}, false
	}
	p, err := s.store.PlayerByID(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Player not found.")
		return p, false
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the player.")
		return p, false
	}
	return p, true
}

// handleGetBot says which model to play against: the player's own bot if
// one is trained, otherwise the base model for their rating.
func (s *Server) handleGetBot(w http.ResponseWriter, r *http.Request) {
	family, valid := botFamily(w, r)
	if !valid {
		return
	}
	p, ok := s.playerFromPath(w, r)
	if !ok {
		return
	}
	out := map[string]any{"baseModel": BaseModelFor(p.Platform, p.Ratings, r.URL.Query().Get("timeClass")), "engineVersion": s.engines.Version()}
	if family == "maia3" {
		out["baseModel"] = "maia3-5m"
	}
	out["modelFamily"] = family
	out["available"] = family != "maia3" || s.cfg.Maia3Enabled
	if b, err := s.store.LatestBotForFamily(r.Context(), p.ID, r.URL.Query().Get("timeClass"), family); err == nil {
		out["bot"] = b
		out["modelUrl"] = fmt.Sprintf("/api/bots/%d.onnx", b.ID)
		if b.HasHistoricalPolicy {
			out["historyUrl"] = fmt.Sprintf("/api/bots/%d/history", b.ID)
		}
		if j, err := s.store.LatestCalibrationJob(r.Context(), b.ID); err == nil {
			out["calibrationJob"] = j
		}
	}
	coverage, coverageErr := s.store.BotCoverage(r.Context(), p.ID, r.URL.Query().Get("timeClass"))
	if coverageErr == nil {
		out["coverage"] = coverage
	}
	if j, err := s.store.LatestBotJobForFamily(r.Context(), p.ID, r.URL.Query().Get("timeClass"), family); err == nil {
		out["job"] = j
		if family == "resnet" && (j.Status == "queued" || j.Status == "running") && !(j.Kind == "bot.fetch" && j.FullHistory) {
			tc := r.URL.Query().Get("timeClass")
			moves, _ := s.store.TrainingMoves(r.Context(), p.ID, tc)
			out["etaSeconds"] = int(botETA(j, p.Platform, moves, s.cfg.BotTrainGames, time.Now()).Seconds())
		}
	}
	if rates, err := s.store.PhaseErrorRates(r.Context(), p.ID, r.URL.Query().Get("timeClass")); err == nil && len(rates) > 0 {
		out["errorRates"] = rates
	}
	writeJSON(w, http.StatusOK, out)
}

// handleTrainBot queues training of a personal bot (deduplicated per player).
func (s *Server) handleTrainBot(w http.ResponseWriter, r *http.Request) {
	family, valid := botFamily(w, r)
	if !valid {
		return
	}
	if family == "maia3" && !s.cfg.Maia3Enabled {
		writeError(w, http.StatusServiceUnavailable, "Maia-3 is not enabled. Configure its checkpoint and review docs/maia3.md before enabling MAIA3_ENABLED.")
		return
	}
	p, ok := s.playerFromPath(w, r)
	if !ok {
		return
	}
	tc := r.URL.Query().Get("timeClass")
	if tc == "" {
		tc = "all"
	}
	if !sources.ValidTimeClass(tc) {
		writeError(w, http.StatusBadRequest, "bad timeClass")
		return
	}
	full := false
	if raw := r.URL.Query().Get("fullHistory"); raw != "" {
		var err error
		full, err = strconv.ParseBool(raw)
		if err != nil {
			writeError(w, http.StatusBadRequest, "bad fullHistory")
			return
		}
	}
	rk, _ := s.rateKey(r)
	if ok, wait := s.scouts.allow(rk, s.cfg.ScoutsPerHour/60); !ok {
		metrics.RateLimited.WithLabelValues("bots").Inc()
		w.Header().Set("Retry-After", fmt.Sprint(int(wait.Seconds())+1))
		writeError(w, http.StatusTooManyRequests, "Too many requests. Please wait a few minutes.")
		return
	}
	// Download their games first (bot.fetch), which then queues training (ml.bot).
	id, err := queue.Enqueue(r.Context(), s.store.Pool, scout.KindBotFetch, scout.BotPayload{PlayerID: p.ID, TimeClass: tc, FullHistory: full, ModelFamily: family},
		queue.Options{Priority: 60, DedupeKey: fmt.Sprintf("%s:%d:%s:%t:%s", scout.KindBotFetch, p.ID, tc, full, family), MaxAttempts: 3})
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not queue training.")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"queued": id != 0, "status": "queued"})
}

func botFamily(w http.ResponseWriter, r *http.Request) (string, bool) {
	family := r.URL.Query().Get("modelFamily")
	if family == "" {
		family = "resnet"
	}
	if family != "resnet" && family != "maia3" {
		writeError(w, http.StatusBadRequest, "bad modelFamily")
		return "", false
	}
	return family, true
}

// handleBotModel serves a bot's ONNX file. Models never change once stored,
// so the response is cacheable forever.
func (s *Server) handleBotModel(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(strings.TrimSuffix(r.PathValue("id"), ".onnx"), 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad model id")
		return
	}
	maia, familyErr := s.store.IsMaiaBot(r.Context(), id)
	if familyErr == nil && maia && !s.cfg.Maia3Enabled {
		writeError(w, http.StatusServiceUnavailable, "Maia-3 model serving is disabled.")
		return
	}
	if familyErr != nil && !errors.Is(familyErr, store.ErrNotFound) {
		writeError(w, http.StatusInternalServerError, "Could not load the model family.")
		return
	}
	blob, sha, err := s.store.BotModel(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Model not found.")
		return
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the model.")
		return
	}
	etag := `"` + sha + `"`
	w.Header().Set("ETag", etag)
	w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
	if r.Header.Get("If-None-Match") == etag {
		w.WriteHeader(http.StatusNotModified)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	_, _ = w.Write(blob)
}

// Timings measured on the development machine (Apple M-series laptop, CPU
// training): 2,000 Chess.com games downloaded in 41 s, 1,975 Lichess games
// in 93 s (its export streams more slowly); training, calibration and export
// took 131 s for 53,192 moves and 259 s for 68,357 (the slower rate is used,
// so the estimate errs long). A typical player has about 27 usable
// moves per game.
const (
	fetchPerGameChessCom = 21 * time.Millisecond
	fetchPerGameLichess  = 47 * time.Millisecond
	trainPerMove         = 3600 * time.Microsecond
	trainFixed           = 10 * time.Second
	movesPerGame         = 27
	minRemainingStep     = 5 * time.Second
)

// botETA estimates how long until a bot job chain finishes. While games
// download it assumes a full download; once training starts it uses the
// player's actual number of moves. A running job's updated_at is when it
// was claimed (lease renewals do not change it).
func botETA(j store.BotJob, platform string, moves, botGames int, now time.Time) time.Duration {
	if botGames <= 0 {
		botGames = 2000
	}
	var elapsed time.Duration
	if j.Status == "running" {
		elapsed = now.Sub(j.UpdatedAt)
	}
	remaining := func(total time.Duration) time.Duration {
		if left := total - elapsed; left > minRemainingStep {
			return left
		}
		return minRemainingStep
	}
	train := func(n int) time.Duration { return trainFixed + time.Duration(n)*trainPerMove }
	if j.Kind == "bot.fetch" {
		expected := botGames * movesPerGame
		if moves > expected {
			expected = moves
		}
		perGame := fetchPerGameChessCom
		if platform == "lichess" {
			perGame = fetchPerGameLichess
		}
		return remaining(time.Duration(botGames)*perGame) + train(expected)
	}
	return remaining(train(moves))
}
