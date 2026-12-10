// Package metrics defines Skewer's Prometheus metrics.
package metrics

import (
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
)

var (
	Registry = prometheus.NewRegistry()

	HTTPRequests = prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "skewer_http_requests_total", Help: "HTTP requests by route and status class.",
	}, []string{"route", "code"})
	HTTPLatency = prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name: "skewer_http_request_seconds", Help: "HTTP latency by route.",
		Buckets: []float64{.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10},
	}, []string{"route"})
	RateLimited = prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "skewer_rate_limited_total", Help: "Requests rejected by the rate limiter.",
	}, []string{"bucket"})

	Jobs = prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "skewer_jobs_total", Help: "Finished jobs by kind and outcome.",
	}, []string{"kind", "outcome"})
	JobSeconds = prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name: "skewer_job_seconds", Help: "Job duration.", Buckets: prometheus.ExponentialBuckets(0.1, 2, 14),
	}, []string{"kind"})
	QueueDepth = prometheus.NewGaugeVec(prometheus.GaugeOpts{
		Name: "skewer_queue_depth", Help: "Queued plus running jobs by kind.",
	}, []string{"kind"})

	EngineSearches = prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name: "skewer_engine_search_seconds", Help: "Stockfish search time by pool.",
		Buckets: []float64{.01, .025, .05, .1, .25, .5, 1, 2, 5},
	}, []string{"pool"})
	EvalCache = prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "skewer_eval_cache_total", Help: "Eval lookups by result (hit, miss) and layer (memory, db).",
	}, []string{"layer", "result"})
	BreakerState = prometheus.NewGaugeVec(prometheus.GaugeOpts{
		Name: "skewer_circuit_open", Help: "1 when the upstream circuit breaker is open.",
	}, []string{"upstream"})
	GamesIngested = prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "skewer_games_ingested_total", Help: "New games stored, by platform.",
	}, []string{"platform"})
)

func init() {
	Registry.MustRegister(collectors.NewGoCollector(), collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}),
		HTTPRequests, HTTPLatency, RateLimited, Jobs, JobSeconds, QueueDepth, EngineSearches, EvalCache, BreakerState, GamesIngested)
}

// BreakerChanged records circuit breaker transitions.
func BreakerChanged(name, state string) {
	v := 0.0
	if state == "open" {
		v = 1
	}
	BreakerState.WithLabelValues(name).Set(v)
}
