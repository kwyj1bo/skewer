package queue

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/backend/internal/testutil"
)

func TestEnqueueDedupe(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	id1, err := Enqueue(ctx, pool, "k", map[string]int{"a": 1}, Options{DedupeKey: "same"})
	if err != nil || id1 == 0 {
		t.Fatalf("first enqueue: %d %v", id1, err)
	}
	id2, err := Enqueue(ctx, pool, "k", map[string]int{"a": 1}, Options{DedupeKey: "same"})
	if err != nil || id2 != 0 {
		t.Fatalf("duplicate live job must be skipped: %d %v", id2, err)
	}
}

func TestRunnerRetriesThenDeadLetters(t *testing.T) {
	pool := testutil.DB(t)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var okRuns, failRuns atomic.Int32
	_, _ = Enqueue(ctx, pool, "ok", nil, Options{})
	_, _ = Enqueue(ctx, pool, "fail", nil, Options{MaxAttempts: 2})
	_, _ = Enqueue(ctx, pool, "perm", nil, Options{MaxAttempts: 5})
	r := &Runner{Pool: pool, Log: testutil.Logger(), ID: "t", Concurrency: 2, Lease: time.Minute, ShutdownGrace: time.Second,
		Handlers: map[string]Handler{
			"ok":   func(ctx context.Context, j Job) error { okRuns.Add(1); return nil },
			"fail": func(ctx context.Context, j Job) error { failRuns.Add(1); return errors.New("boom") },
			"perm": func(ctx context.Context, j Job) error { return Permanent(errors.New("bad input")) },
		}}
	// Make retries immediate for the test.
	go func() {
		for ctx.Err() == nil {
			_, _ = pool.Exec(context.Background(), `UPDATE jobs SET run_after = now() WHERE status = 'queued'`)
			time.Sleep(50 * time.Millisecond)
		}
	}()
	done := make(chan struct{})
	go func() { r.Run(ctx); close(done) }()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		var n int
		_ = pool.QueryRow(context.Background(), `SELECT count(*) FROM jobs WHERE status IN ('done','dead')`).Scan(&n)
		if n == 3 {
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	cancel()
	<-done
	statuses := map[string]string{}
	rows, _ := pool.Query(context.Background(), `SELECT kind, status FROM jobs`)
	for rows.Next() {
		var k, s string
		_ = rows.Scan(&k, &s)
		statuses[k] = s
	}
	if statuses["ok"] != "done" || statuses["fail"] != "dead" || statuses["perm"] != "dead" {
		t.Fatalf("unexpected statuses: %v", statuses)
	}
	if failRuns.Load() != 2 {
		t.Fatalf("fail job should run max_attempts=2 times, ran %d", failRuns.Load())
	}
}
