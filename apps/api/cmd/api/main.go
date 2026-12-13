// Command api serves Skewer's HTTP API.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/api"
	"github.com/kwyj1bo/skewer/apps/api/internal/config"
	"github.com/kwyj1bo/skewer/apps/api/internal/db"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("svc", "api")
	if err := run(log); err != nil {
		log.Error("fatal", "err", err)
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	cfg, err := config.Load()
	if err != nil {
		return err
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	pool, err := db.Open(ctx, cfg.DatabaseURL, cfg.DBMaxConns)
	if err != nil {
		return err
	}
	defer pool.Close()
	if err := db.Migrate(ctx, pool, log); err != nil {
		return err
	}

	path, err := engine.FindStockfish(cfg.StockfishPath)
	if err != nil {
		return err
	}
	// Bulkhead: the API owns only the small interactive pool.
	engines, err := engine.NewPool("interactive", path, cfg.InteractivePool, cfg.EngineHashMB)
	if err != nil {
		return err
	}
	defer engines.Close()
	engines.OnSearch = func(p string, d time.Duration, _ error) {
		metrics.EngineSearches.WithLabelValues(p).Observe(d.Seconds())
	}

	hub := api.NewHub(pool, log)
	go hub.Run(ctx)

	srv := &http.Server{
		Addr:              cfg.HTTPAddr,
		Handler:           api.NewServer(cfg, log, store.New(pool), engines, hub).Handler(),
		ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout:       30 * time.Second,
		IdleTimeout:       120 * time.Second,
		// No WriteTimeout: SSE streams stay open; handlers bound their own work.
	}
	errc := make(chan error, 1)
	go func() {
		log.Info("listening", "addr", cfg.HTTPAddr)
		if err := srv.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
			errc <- err
		}
		close(errc)
	}()
	select {
	case err := <-errc:
		return err
	case <-ctx.Done():
	}
	// Graceful shutdown: stop accepting, let in-flight requests finish.
	log.Info("shutting down")
	sctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	return srv.Shutdown(sctx)
}
