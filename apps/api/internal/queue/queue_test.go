package queue

import (
	"bytes"
	"context"
	"errors"
	"log/slog"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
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

func TestStaleWorkerCannotCompleteReclaimedJob(t *testing.T) {
	for _, outcome := range []string{"done", "retry", "permanent", "exhausted", "interrupted", "heartbeat"} {
		t.Run(outcome, func(t *testing.T) {
			pool := testutil.DB(t)
			ctx := context.Background()
			maxAttempts := 5
			if outcome == "exhausted" {
				maxAttempts = 1
			}
			id, err := Enqueue(ctx, pool, "work", nil, Options{MaxAttempts: maxAttempts})
			if err != nil {
				t.Fatal(err)
			}
			var logs bytes.Buffer
			deadCalls := 0
			heartbeatCancelled := false
			r := &Runner{Pool: pool, Log: slog.New(slog.NewTextHandler(&logs, nil)), ID: "worker", Lease: time.Minute,
				Handlers: map[string]Handler{"work": func(ctx context.Context, _ Job) error {
					switch outcome {
					case "done":
						return nil
					case "permanent":
						return Permanent(errors.New("bad input"))
					case "heartbeat":
						select {
						case <-ctx.Done():
							heartbeatCancelled = true
						case <-time.After(time.Second):
							t.Error("stale heartbeat did not cancel the handler")
						}
						return ctx.Err()
					default:
						return errors.New("failed")
					}
				}}, Hooks: Hooks{OnDead: func(context.Context, Job, error) { deadCalls++ }}}
			stale := claimJob(t, r)
			if _, err := pool.Exec(ctx, `UPDATE jobs SET locked_until = now() - interval '1 second' WHERE id = $1`, id); err != nil {
				t.Fatal(err)
			}
			if _, err := pool.Exec(ctx, `UPDATE jobs SET status = 'queued', locked_until = NULL WHERE status = 'running' AND locked_until < now()`); err != nil {
				t.Fatal(err)
			}
			current := claimJob(t, r)
			if current.ID != stale.ID || current.Claim == "" || current.Claim == stale.Claim {
				t.Fatalf("expected fresh claim for same job: stale=%+v current=%+v", stale, current)
			}
			snapshot := func() string {
				var row string
				if err := pool.QueryRow(ctx, `SELECT row_to_json(jobs)::text FROM jobs WHERE id = $1`, id).Scan(&row); err != nil {
					t.Fatal(err)
				}
				return row
			}
			before := snapshot()
			execCtx, cancel := context.WithCancel(ctx)
			defer cancel()
			if outcome == "interrupted" {
				cancel()
			}
			if outcome == "heartbeat" {
				r.Lease = 60 * time.Millisecond
			}
			r.execute(execCtx, stale)
			if outcome == "heartbeat" && !heartbeatCancelled {
				t.Fatal("handler did not observe lost lease cancellation")
			}
			if after := snapshot(); after != before {
				t.Fatalf("stale worker changed new claim: before=%s after=%s", before, after)
			}
			if deadCalls != 0 || !strings.Contains(logs.String(), "level=WARN msg=\"lost lease\"") {
				t.Fatalf("lost lease: dead calls=%d logs=%s", deadCalls, logs.String())
			}
			r.Handlers["work"] = func(context.Context, Job) error { return nil }
			r.execute(ctx, current)
			var status string
			if err := pool.QueryRow(ctx, `SELECT status FROM jobs WHERE id = $1`, id).Scan(&status); err != nil {
				t.Fatal(err)
			}
			if status != "done" {
				t.Fatalf("current worker did not complete its claim: %q", status)
			}
		})
	}
}

func TestRunnerJobTimeout(t *testing.T) {
	for _, tc := range []struct {
		name      string
		timeout   time.Duration
		overrides map[string]time.Duration
		limited   bool
	}{
		{name: "default", timeout: 20 * time.Millisecond, limited: true},
		{name: "kind override", timeout: time.Hour, overrides: map[string]time.Duration{"work": 20 * time.Millisecond}, limited: true},
		{name: "unmatched kind", timeout: 20 * time.Millisecond, overrides: map[string]time.Duration{"other": time.Hour}, limited: true},
		{name: "no limit"},
		{name: "kind disables limit", timeout: time.Hour, overrides: map[string]time.Duration{"work": 0}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			pool := testutil.DB(t)
			ctx := context.Background()
			id, err := Enqueue(ctx, pool, "work", nil, Options{})
			if err != nil {
				t.Fatal(err)
			}
			var handlerErr error
			r := &Runner{Pool: pool, Log: testutil.Logger(), ID: "worker", Lease: time.Minute,
				JobTimeout: tc.timeout, KindTimeouts: tc.overrides,
				Handlers: map[string]Handler{"work": func(ctx context.Context, _ Job) error {
					_, limited := ctx.Deadline()
					if limited != tc.limited {
						t.Errorf("handler deadline present=%v, want %v", limited, tc.limited)
					}
					if tc.limited {
						select {
						case <-ctx.Done():
							handlerErr = ctx.Err()
						case <-time.After(time.Second):
							t.Error("handler was not cancelled at deadline")
						}
					}
					// Even a handler returning nil after its deadline must be retried.
					return nil
				}}}
			r.execute(ctx, claimJob(t, r))
			var status string
			var lastError *string
			var attempts int
			var delayed bool
			if err := pool.QueryRow(ctx, `SELECT status, last_error, attempts, run_after > now() FROM jobs WHERE id = $1`, id).
				Scan(&status, &lastError, &attempts, &delayed); err != nil {
				t.Fatal(err)
			}
			if !tc.limited {
				if status != "done" {
					t.Fatalf("unlimited handler status=%q", status)
				}
				return
			}
			if !errors.Is(handlerErr, context.DeadlineExceeded) || status != "queued" || attempts != 1 || !delayed || lastError == nil || *lastError != context.DeadlineExceeded.Error() {
				t.Fatalf("deadline failure: handler=%v status=%s attempts=%d delayed=%v error=%v", handlerErr, status, attempts, delayed, lastError)
			}
		})
	}
}

func TestRunnerOnDead(t *testing.T) {
	for _, permanent := range []bool{true, false} {
		name := "attempts exhausted"
		if permanent {
			name = "permanent error"
		}
		t.Run(name, func(t *testing.T) {
			pool := testutil.DB(t)
			ctx := context.Background()
			id, err := Enqueue(ctx, pool, "work", map[string]int{"scout": 1}, Options{MaxAttempts: 2})
			if err != nil {
				t.Fatal(err)
			}
			failure := errors.New("failed")
			calls := 0
			r := &Runner{Pool: pool, Log: testutil.Logger(), ID: "worker", Lease: time.Minute,
				Handlers: map[string]Handler{"work": func(context.Context, Job) error {
					if permanent {
						return Permanent(failure)
					}
					return failure
				}}, Hooks: Hooks{OnDead: func(ctx context.Context, job Job, err error) {
					calls++
					if ctx.Err() != nil || job.ID != id || job.Kind != "work" || job.Claim == "" || len(job.Payload) == 0 || !errors.Is(err, failure) {
						t.Errorf("unexpected hook: ctx=%v job=%+v err=%v", ctx.Err(), job, err)
					}
					var status string
					if err := pool.QueryRow(ctx, `SELECT status FROM jobs WHERE id = $1`, id).Scan(&status); err != nil {
						t.Error(err)
					}
					if status != "dead" {
						t.Errorf("hook ran before dead write: %q", status)
					}
				}}}
			job := claimJob(t, r)
			r.execute(ctx, job)
			if !permanent {
				if calls != 0 {
					t.Fatalf("hook fired on retry: %d", calls)
				}
				if _, err := pool.Exec(ctx, `UPDATE jobs SET run_after = now() WHERE id = $1`, id); err != nil {
					t.Fatal(err)
				}
				job = claimJob(t, r)
				r.execute(ctx, job)
			}
			// Repeating a terminal write with the same token must not notify twice.
			r.execute(ctx, job)
			if calls != 1 {
				t.Fatalf("OnDead calls=%d, want 1", calls)
			}
		})
	}
}

func claimJob(t *testing.T, r *Runner) *Job {
	t.Helper()
	job, err := r.claim(context.Background())
	if err != nil || job == nil {
		t.Fatalf("claim: job=%v err=%v", job, err)
	}
	return job
}

func TestYieldRetainsJobWithoutConsumingRetry(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	_, err := Enqueue(ctx, pool, "slice", nil, Options{MaxAttempts: 1})
	if err != nil {
		t.Fatal(err)
	}
	r := &Runner{Pool: pool, Log: testutil.Logger(), ID: "test", Lease: time.Minute, Handlers: map[string]Handler{"slice": func(context.Context, Job) error { return ErrYield }}}
	j := claimJob(t, r)
	r.execute(ctx, j)
	var status string
	var attempts int
	if err := pool.QueryRow(ctx, `SELECT status,attempts FROM jobs WHERE id=$1`, j.ID).Scan(&status, &attempts); err != nil {
		t.Fatal(err)
	}
	if status != "queued" || attempts != 0 {
		t.Fatalf("yield: %s attempts=%d", status, attempts)
	}
}
