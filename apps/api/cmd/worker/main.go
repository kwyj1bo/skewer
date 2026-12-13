// Command worker runs Skewer's background jobs (fetching and analysing games).
package main

import (
	"context"
	"fmt"
	"log/slog"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/config"
	"github.com/kwyj1bo/skewer/apps/api/internal/db"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/scout"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/watch"
	"net/http"

	"github.com/prometheus/client_golang/prometheus/promhttp"
)

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("svc", "worker")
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
	engines, err := engine.NewPool("batch", path, cfg.BatchPool, cfg.EngineHashMB)
	if err != nil {
		return err
	}
	defer engines.Close()
	engines.OnSearch = func(p string, d time.Duration, _ error) {
		metrics.EngineSearches.WithLabelValues(p).Observe(d.Seconds())
	}

	lichess := sources.NewLichess(cfg.LichessBaseURL, cfg.UserAgent, cfg.LichessToken)
	chesscom := sources.NewChessCom(cfg.ChessComBaseURL, cfg.UserAgent)
	lichess.Client.Breaker.OnChange = metrics.BreakerChanged
	chesscom.Client.Breaker.OnChange = metrics.BreakerChanged
	// Game exports are long streams; the overall job context bounds them.
	lichess.Client.AttemptTimeout = 0
	chesscom.Client.AttemptTimeout = 30 * time.Second

	svc := &scout.Service{
		Store:    store.New(pool),
		Fetchers: map[string]sources.Fetcher{sources.PlatformLichess: lichess, sources.PlatformChessCom: chesscom},
		Engines:  engines,
		Depth:    cfg.AnalysisDepth,
		Log:      log,
		BotGames: cfg.BotTrainGames,
	}
	if cfg.DeepDepth > 0 {
		svc.Deep = &scout.Deep{Engine: engines, Name: engines.Version(), Cache: svc.Store, Depth: cfg.DeepDepth, Workers: engines.Size()}
	}
	watcher := &watch.Service{Pool: pool, Log: log, Hour: cfg.WatchlistHourUTC}
	handlers := svc.Handlers()
	for k, h := range watcher.Handlers() {
		handlers[k] = h
	}
	go watcher.Run(ctx, 5*time.Minute)

	host, _ := os.Hostname()
	runner := &queue.Runner{
		Pool: pool, Log: log, ID: fmt.Sprintf("%s-%d", host, os.Getpid()),
		Concurrency: cfg.WorkerConcurrency, Lease: cfg.JobLease, Handlers: handlers,
		// No job may run forever: a stalled download or a hung engine would
		// hold a worker slot and its lease indefinitely.
		JobTimeout:   30 * time.Minute,
		KindTimeouts: map[string]time.Duration{scout.KindDeep: 10 * time.Minute},
		Hooks: queue.Hooks{OnDead: func(ctx context.Context, job queue.Job, err error) {
			scout.FailOnDead(ctx, svc.Store, log, job, err)
		}, OnDone: func(kind string, d time.Duration, outcome string) {
			metrics.Jobs.WithLabelValues(kind, outcome).Inc()
			metrics.JobSeconds.WithLabelValues(kind).Observe(d.Seconds())
		}},
	}

	// Queue depth gauge and a /metrics endpoint for this process.
	go func() {
		t := time.NewTicker(15 * time.Second)
		defer t.Stop()
		for {
			if depth, err := queue.Depth(ctx, pool); err == nil {
				metrics.QueueDepth.Reset()
				for k, n := range depth {
					metrics.QueueDepth.WithLabelValues(k).Set(float64(n))
				}
			}
			select {
			case <-ctx.Done():
				return
			case <-t.C:
			}
		}
	}()
	if addr := os.Getenv("METRICS_ADDR"); addr != "" {
		go func() {
			_ = http.ListenAndServe(addr, promhttp.HandlerFor(metrics.Registry, promhttp.HandlerOpts{}))
		}()
	}

	log.Info("worker started", "concurrency", cfg.WorkerConcurrency, "engines", cfg.BatchPool, "depth", cfg.AnalysisDepth)
	runner.Run(ctx)
	log.Info("worker stopped")
	return nil
}
