// Package queue is a durable job queue on a Postgres table.
//
// Workers claim jobs with SELECT ... FOR UPDATE SKIP LOCKED, so many workers
// can pull from one table without blocking each other. Delivery is
// at-least-once: a job whose worker dies is handed out again after its lease
// expires, so every handler must be idempotent. Failed jobs are retried with
// exponential backoff and jitter; after max_attempts they become "dead" (the
// dead-letter state) and keep their last error for inspection.
//
// Because the queue lives in the same database as the data, a job can be
// enqueued in the same transaction as the rows that caused it. That avoids
// the dual-write problem without an outbox table.
package queue

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Querier is satisfied by *pgxpool.Pool and pgx.Tx.
type Querier interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

type Options struct {
	Priority    int16
	DedupeKey   string
	RunAfter    time.Time
	MaxAttempts int
}

// Enqueue adds a job. With a DedupeKey, a second live job with the same key
// is not created and the returned id is 0.
func Enqueue(ctx context.Context, q Querier, kind string, payload any, opt Options) (int64, error) {
	body, err := json.Marshal(payload)
	if err != nil {
		return 0, err
	}
	if opt.Priority == 0 {
		opt.Priority = 100
	}
	if opt.MaxAttempts == 0 {
		opt.MaxAttempts = 5
	}
	// "Now" comes from the database, the same clock claim() compares with:
	// the app's clock may be skewed against it (a container VM, another host),
	// which would delay new jobs.
	var runAfter *time.Time
	if !opt.RunAfter.IsZero() {
		runAfter = &opt.RunAfter
	}
	var dedupe *string
	if opt.DedupeKey != "" {
		dedupe = &opt.DedupeKey
	}
	var id int64
	err = q.QueryRow(ctx, `
		INSERT INTO jobs (kind, payload, priority, max_attempts, run_after, dedupe_key)
		VALUES ($1, $2, $3, $4, coalesce($5::timestamptz, now()), $6)
		ON CONFLICT (dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('queued', 'running')
		DO NOTHING
		RETURNING id`, kind, body, opt.Priority, opt.MaxAttempts, runAfter, dedupe).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return 0, nil
	}
	return id, err
}

// Job is a claimed job.
type Job struct {
	ID          int64
	Claim       string
	Kind        string
	Payload     json.RawMessage
	Attempts    int
	MaxAttempts int
}

// Handler processes one job. Return Permanent(err) for errors a retry
// cannot fix.
type Handler func(ctx context.Context, job Job) error

type permanentError struct{ err error }

func (p permanentError) Error() string { return p.err.Error() }
func (p permanentError) Unwrap() error { return p.err }

// Permanent marks an error as not worth retrying.
func Permanent(err error) error { return permanentError{err} }

// Hooks let the caller record metrics and react to dead jobs.
type Hooks struct {
	// OnDead runs best effort after a successful transition to dead.
	OnDead func(ctx context.Context, job Job, err error)
	OnDone func(kind string, d time.Duration, outcome string) // outcome: ok, retry, dead, interrupted
}

// Runner pulls jobs of the kinds it has handlers for.
type Runner struct {
	Pool        *pgxpool.Pool
	Log         *slog.Logger
	ID          string
	Concurrency int
	Lease       time.Duration
	Handlers    map[string]Handler
	Hooks       Hooks
	// JobTimeout limits handler execution; zero means no limit.
	JobTimeout time.Duration
	// KindTimeouts overrides JobTimeout, including zero to disable a limit.
	KindTimeouts map[string]time.Duration
	// ShutdownGrace is how long running jobs may continue after Run's
	// context is cancelled before they are interrupted and re-queued.
	ShutdownGrace time.Duration
}

func (r *Runner) kinds() []string {
	out := make([]string, 0, len(r.Handlers))
	for k := range r.Handlers {
		out = append(out, k)
	}
	return out
}

func (r *Runner) claim(ctx context.Context) (*Job, error) {
	var j Job
	err := r.Pool.QueryRow(ctx, `
		UPDATE jobs SET status = 'running', attempts = attempts + 1, claim = gen_random_uuid(),
		       locked_until = now() + $1::interval, locked_by = $2, updated_at = now()
		WHERE id = (
			SELECT id FROM jobs
			WHERE status = 'queued' AND run_after <= now() AND kind = ANY($3)
			ORDER BY priority, run_after, id
			FOR UPDATE SKIP LOCKED
			LIMIT 1)
		RETURNING id, claim::text, kind, payload, attempts, max_attempts`,
		fmt.Sprintf("%d milliseconds", r.Lease.Milliseconds()), r.ID, r.kinds()).
		Scan(&j.ID, &j.Claim, &j.Kind, &j.Payload, &j.Attempts, &j.MaxAttempts)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &j, nil
}

// Run blocks until ctx is cancelled and all running jobs have finished or
// been interrupted.
func (r *Runner) Run(ctx context.Context) {
	if r.Concurrency < 1 {
		r.Concurrency = 1
	}
	if r.ShutdownGrace == 0 {
		r.ShutdownGrace = 20 * time.Second
	}
	// Jobs run on their own context so shutdown can give them a grace period.
	jobCtx, cancelJobs := context.WithCancel(context.Background())
	defer cancelJobs()
	go func() {
		<-ctx.Done()
		time.Sleep(r.ShutdownGrace)
		cancelJobs()
	}()
	go r.reap(ctx)

	var wg sync.WaitGroup
	for i := 0; i < r.Concurrency; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			idle := 200 * time.Millisecond
			for ctx.Err() == nil {
				job, err := r.claim(ctx)
				if err != nil {
					if ctx.Err() == nil {
						r.Log.Error("claim job", "err", err)
					}
					sleep(ctx, 2*time.Second)
					continue
				}
				if job == nil {
					sleep(ctx, idle)
					if idle < time.Second {
						idle *= 2
					}
					continue
				}
				idle = 200 * time.Millisecond
				r.execute(jobCtx, job)
			}
		}()
	}
	wg.Wait()
}

func sleep(ctx context.Context, d time.Duration) {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
	case <-t.C:
	}
}

// reap returns jobs whose worker vanished (lease expired) to the queue and
// deletes finished jobs older than a week.
func (r *Runner) reap(ctx context.Context) {
	t := time.NewTicker(30 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			tag, err := r.Pool.Exec(ctx, `UPDATE jobs SET status = 'queued', locked_until = NULL, updated_at = now()
				WHERE status = 'running' AND locked_until < now()`)
			if err == nil && tag.RowsAffected() > 0 {
				r.Log.Warn("re-queued jobs with expired leases", "count", tag.RowsAffected())
			}
			_, _ = r.Pool.Exec(ctx, `DELETE FROM jobs WHERE status = 'done' AND updated_at < now() - interval '7 days'`)
		}
	}
}

// Depth returns queued job counts by kind (for metrics and load shedding).
func Depth(ctx context.Context, pool *pgxpool.Pool) (map[string]int, error) {
	rows, err := pool.Query(ctx, `SELECT kind, count(*) FROM jobs WHERE status IN ('queued', 'running') GROUP BY kind`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := map[string]int{}
	for rows.Next() {
		var k string
		var n int
		if err := rows.Scan(&k, &n); err != nil {
			return nil, err
		}
		out[k] = n
	}
	return out, rows.Err()
}
