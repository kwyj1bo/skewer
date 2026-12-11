package api

import (
	"errors"
	"fmt"
	"net/http"
	"strconv"
	"strings"

	"github.com/kwyj1bo/skewer/backend/internal/metrics"
	"github.com/kwyj1bo/skewer/backend/internal/queue"
	"github.com/kwyj1bo/skewer/backend/internal/scout"
	"github.com/kwyj1bo/skewer/backend/internal/store"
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
	p, ok := s.playerFromPath(w, r)
	if !ok {
		return
	}
	out := map[string]any{"baseModel": BaseModelFor(p.Platform, p.Ratings, r.URL.Query().Get("timeClass"))}
	if b, err := s.store.LatestBot(r.Context(), p.ID); err == nil {
		out["bot"] = b
		out["modelUrl"] = fmt.Sprintf("/api/bots/%d.onnx", b.ID)
	}
	if j, err := s.store.LatestBotJob(r.Context(), p.ID); err == nil {
		out["job"] = j
	}
	if rates, err := s.store.PhaseErrorRates(r.Context(), p.ID, r.URL.Query().Get("timeClass")); err == nil && len(rates) > 0 {
		out["errorRates"] = rates
	}
	writeJSON(w, http.StatusOK, out)
}

// handleTrainBot queues training of a personal bot (deduplicated per player).
func (s *Server) handleTrainBot(w http.ResponseWriter, r *http.Request) {
	p, ok := s.playerFromPath(w, r)
	if !ok {
		return
	}
	rk, _ := s.rateKey(r)
	if ok, wait := s.scouts.allow(rk, s.cfg.ScoutsPerHour/60); !ok {
		metrics.RateLimited.WithLabelValues("bots").Inc()
		w.Header().Set("Retry-After", fmt.Sprint(int(wait.Seconds())+1))
		writeError(w, http.StatusTooManyRequests, "Too many requests. Please wait a few minutes.")
		return
	}
	// Download their games first (bot.fetch), which then queues training (ml.bot).
	id, err := queue.Enqueue(r.Context(), s.store.Pool, scout.KindBotFetch, scout.BotPayload{PlayerID: p.ID, TimeClass: r.URL.Query().Get("timeClass")},
		queue.Options{Priority: 60, DedupeKey: fmt.Sprintf("%s:%d", scout.KindBotFetch, p.ID), MaxAttempts: 3})
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not queue training.")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"queued": id != 0, "status": "queued"})
}

// handleBotModel serves a bot's ONNX file. Models never change once stored,
// so the response is cacheable forever.
func (s *Server) handleBotModel(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(strings.TrimSuffix(r.PathValue("id"), ".onnx"), 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad model id")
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
