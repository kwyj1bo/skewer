// Package config reads all settings from environment variables
// (12-factor style), with defaults for local development.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

type Config struct {
	Env         string // "dev" or "prod"
	HTTPAddr    string
	DatabaseURL string
	DBMaxConns  int32

	StockfishPath   string
	InteractivePool int // bulkhead: engines for requests people wait on
	BatchPool       int // engines for scout analysis
	EngineHashMB    int
	AnalysisDepth   int // depth for scout analysis
	DeepDepth       int // depth for the deep check of reported mistakes and puzzles (0 = off)
	InteractiveMS   int // default think time for interactive requests

	LichessBaseURL  string
	LichessToken    string
	ChessComBaseURL string
	UserAgent       string

	PublicURL       string   // where the frontend is served, for OAuth redirects
	AllowedOrigins  []string // CORS
	CookieSecure    bool
	TrustProxy      bool // trust the first X-Forwarded-For hop (behind the Next.js proxy)
	LichessClientID string

	WorkerConcurrency int
	JobLease          time.Duration
	WatchlistHourUTC  int // the daily watchlist re-scout starts after this hour

	MaxGamesPerScout int
	BotTrainGames    int
	Maia3Enabled     bool
	MaxQueuedJobs    int // load shedding threshold

	RateAnonPerMin float64
	RateUserPerMin float64
	ScoutsPerHour  float64
}

func env(key, def string) string {
	if v, ok := os.LookupEnv(key); ok && strings.TrimSpace(v) != "" {
		return strings.TrimSpace(v)
	}
	return def
}

func envInt(key string, def int) (int, error) {
	v := env(key, "")
	if v == "" {
		return def, nil
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return 0, fmt.Errorf("%s: %w", key, err)
	}
	return n, nil
}

func envFloat(key string, def float64) (float64, error) {
	v := env(key, "")
	if v == "" {
		return def, nil
	}
	return strconv.ParseFloat(v, 64)
}

// Load reads and validates the configuration.
func Load() (Config, error) {
	c := Config{
		Env:             env("SKEWER_ENV", "dev"),
		HTTPAddr:        env("HTTP_ADDR", ":8080"),
		DatabaseURL:     env("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer?sslmode=disable"),
		StockfishPath:   env("STOCKFISH_PATH", ""),
		LichessBaseURL:  env("LICHESS_BASE_URL", "https://lichess.org"),
		LichessToken:    env("LICHESS_TOKEN", ""),
		ChessComBaseURL: env("CHESSCOM_BASE_URL", "https://api.chess.com"),
		UserAgent:       env("USER_AGENT", "skewer-scout/2.0 (+https://github.com/kwyj1bo/skewer)"),
		PublicURL:       strings.TrimRight(env("PUBLIC_URL", "http://localhost:3000"), "/"),
		LichessClientID: env("LICHESS_CLIENT_ID", "skewer-scout"),
		Maia3Enabled:    env("MAIA3_ENABLED", "false") == "true",
	}
	var err error
	ints := []struct {
		key string
		def int
		dst *int
	}{
		{"INTERACTIVE_ENGINES", 2, &c.InteractivePool},
		{"BATCH_ENGINES", 4, &c.BatchPool},
		{"ENGINE_HASH_MB", 32, &c.EngineHashMB},
		{"ANALYSIS_DEPTH", 12, &c.AnalysisDepth},
		{"DEEP_DEPTH", 18, &c.DeepDepth},
		{"INTERACTIVE_MS", 600, &c.InteractiveMS},
		{"WORKER_CONCURRENCY", 2, &c.WorkerConcurrency},
		{"MAX_GAMES_PER_SCOUT", 300, &c.MaxGamesPerScout},
		{"BOT_TRAIN_GAMES", 2000, &c.BotTrainGames},
		{"MAX_QUEUED_JOBS", 200, &c.MaxQueuedJobs},
		{"WATCHLIST_HOUR_UTC", 2, &c.WatchlistHourUTC},
	}
	for _, i := range ints {
		if *i.dst, err = envInt(i.key, i.def); err != nil {
			return c, err
		}
	}
	maxConns, err := envInt("DB_MAX_CONNS", 10)
	if err != nil {
		return c, err
	}
	c.DBMaxConns = int32(maxConns)
	leaseSec, err := envInt("JOB_LEASE_SECONDS", 600)
	if err != nil {
		return c, err
	}
	c.JobLease = time.Duration(leaseSec) * time.Second
	if c.RateAnonPerMin, err = envFloat("RATE_ANON_PER_MIN", 60); err != nil {
		return c, err
	}
	if c.RateUserPerMin, err = envFloat("RATE_USER_PER_MIN", 240); err != nil {
		return c, err
	}
	if c.ScoutsPerHour, err = envFloat("SCOUTS_PER_HOUR", 20); err != nil {
		return c, err
	}
	for _, o := range strings.Split(env("ALLOWED_ORIGINS", c.PublicURL), ",") {
		if o = strings.TrimSpace(o); o != "" {
			c.AllowedOrigins = append(c.AllowedOrigins, o)
		}
	}
	c.CookieSecure = strings.HasPrefix(c.PublicURL, "https://")
	c.TrustProxy = env("TRUST_PROXY", "false") == "true"

	switch {
	case c.InteractivePool < 1 || c.BatchPool < 1:
		return c, fmt.Errorf("engine pools must have at least 1 engine")
	case c.DeepDepth != 0 && (c.DeepDepth < c.AnalysisDepth || c.DeepDepth > 30):
		return c, fmt.Errorf("DEEP_DEPTH must be 0 or between ANALYSIS_DEPTH and 30")
	case c.AnalysisDepth < 4 || c.AnalysisDepth > 30:
		return c, fmt.Errorf("ANALYSIS_DEPTH must be 4..30")
	case c.MaxGamesPerScout < 10:
		return c, fmt.Errorf("MAX_GAMES_PER_SCOUT must be >= 10")
	}
	return c, nil
}
