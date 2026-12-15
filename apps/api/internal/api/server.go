// Package api is Skewer's HTTP layer: routing, validation, middleware and
// JSON/SSE responses. Business logic lives in scout, store and engine.
package api

import (
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"

	lru "github.com/hashicorp/golang-lru/v2"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"golang.org/x/sync/singleflight"

	"github.com/kwyj1bo/skewer/apps/api/internal/config"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

type Server struct {
	cfg     config.Config
	log     *slog.Logger
	store   *store.Store
	engines *engine.Pool // interactive pool (bulkhead)
	hub     *Hub
	oauth   *LichessOAuth

	general *limiter
	scouts  *limiter
	flight  singleflight.Group
	// analysisCache keeps recent interactive analyses in memory (LRU) in
	// front of the Postgres eval cache.
	analysisCache *lru.Cache[string, []AnalysisLine]
}

func NewServer(cfg config.Config, log *slog.Logger, st *store.Store, engines *engine.Pool, hub *Hub) *Server {
	cache, _ := lru.New[string, []AnalysisLine](4096)
	return &Server{
		cfg: cfg, log: log, store: st, engines: engines, hub: hub,
		oauth:         &LichessOAuth{BaseURL: cfg.LichessBaseURL, ClientID: cfg.LichessClientID, PublicURL: cfg.PublicURL},
		general:       newLimiter("general", cfg.RateAnonPerMin, 30),
		scouts:        newLimiter("scouts", cfg.ScoutsPerHour/60, 5),
		analysisCache: cache,
	}
}

// Handler builds the router and middleware chain.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, 200, map[string]string{"status": "ok"}) })
	mux.HandleFunc("GET /readyz", s.handleReady)
	mux.Handle("GET /metrics", promhttp.HandlerFor(metrics.Registry, promhttp.HandlerOpts{}))

	mux.HandleFunc("POST /api/scouts", s.handleCreateScout)
	mux.HandleFunc("GET /api/scouts/{id}", s.handleGetScout)
	mux.HandleFunc("GET /api/scouts/{id}/events", s.handleScoutEvents)
	mux.HandleFunc("POST /api/scouts/{id}/deep", s.handleRequestDeep)
	mux.HandleFunc("GET /api/scouts/{id}/games", s.handleScoutGames)
	mux.HandleFunc("GET /api/scouts/{id}/pgn", s.handleScoutPGN)
	mux.HandleFunc("GET /api/players/{platform}/{username}", s.handleGetPlayer)
	mux.HandleFunc("GET /api/players/{id}/moves", s.handlePlayerMoves)
	mux.HandleFunc("GET /api/players/{id}/bot", s.handleGetBot)
	mux.HandleFunc("POST /api/players/{id}/bot", s.handleTrainBot)
	mux.HandleFunc("POST /api/players/{id}/bot/calibrate", s.handleCalibrateBot)
	mux.HandleFunc("GET /api/bots/{id}", s.handleBotModel)
	mux.HandleFunc("GET /api/bots/{id}/history", s.handleBotHistory)
	mux.HandleFunc("GET /api/positions/{hash}", s.handleGetPosition)
	mux.HandleFunc("GET /api/mistakes/{game}/{ply}/similar", s.handleSimilarMistakes)
	mux.HandleFunc("POST /api/analyse", s.handleAnalyse)
	mux.HandleFunc("POST /api/uploads", s.handleUpload)

	mux.HandleFunc("GET /api/auth/lichess/login", s.handleLogin)
	mux.HandleFunc("GET /api/auth/lichess/callback", s.handleCallback)
	mux.HandleFunc("POST /api/auth/logout", s.handleLogout)
	mux.HandleFunc("GET /api/me", s.handleMe)
	mux.HandleFunc("GET /api/watchlist", s.handleWatchlist)
	mux.HandleFunc("POST /api/watchlist", s.handleWatch)
	mux.HandleFunc("DELETE /api/watchlist/{player}", s.handleUnwatch)
	mux.HandleFunc("POST /api/notifications/read", s.handleReadNotifications)

	var h http.Handler = mux
	h = s.withRateLimit(h)
	h = s.withSession(h)
	h = withCORS(s.cfg.AllowedOrigins, h)
	h = withSecurityHeaders(h)
	h = withRecover(s.log, h)
	h = withLogging(s.log, h)
	h = withRequestID(h)
	return h
}

func (s *Server) handleReady(w http.ResponseWriter, r *http.Request) {
	if err := s.store.Pool.Ping(r.Context()); err != nil {
		writeError(w, http.StatusServiceUnavailable, "database unavailable")
		return
	}
	writeJSON(w, 200, map[string]string{"status": "ready"})
}

type apiError struct {
	Error string `json:"error"`
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, apiError{Error: msg})
}

// readJSON decodes a size-limited JSON body and rejects unknown fields.
func readJSON(w http.ResponseWriter, r *http.Request, v any) error {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	if err := dec.Decode(v); err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			return errors.New("request body too large")
		}
		return errors.New("invalid JSON body: " + err.Error())
	}
	return nil
}
