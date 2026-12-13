package queue

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/resilience"
)

func (r *Runner) execute(ctx context.Context, job *Job) {
	log := r.Log.With("job_id", job.ID, "kind", job.Kind, "attempt", job.Attempts)
	runCtx, cancel := r.handlerContext(ctx, job.Kind)
	defer cancel()

	leaseDone := make(chan struct{})
	go func() {
		defer close(leaseDone)
		r.renewLease(runCtx, job, cancel)
	}()

	t0 := time.Now()
	err := safeCall(runCtx, r.Handlers[job.Kind], *job)
	// Past the deadline the handler's result is not trusted even if it
	// returned nil: it may have stopped early on the cancelled context.
	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		err = context.DeadlineExceeded
	}
	cancel()
	<-leaseDone

	outcome := "ok"
	bg := context.Background()
	switch {
	case errors.Is(err, ErrYield):
		outcome = "yield"
		if !r.writeClaim(bg, job, `UPDATE jobs SET status = 'queued', attempts = attempts - 1,
            locked_until = NULL, run_after = now(), updated_at = now()
            WHERE id = $1 AND claim = $2 AND status = 'running'`) {
			return
		}
	case err == nil:
		if !r.writeClaim(bg, job, `UPDATE jobs SET status = 'done', locked_until = NULL, last_error = NULL, updated_at = now()
			WHERE id = $1 AND claim = $2 AND status = 'running'`) {
			return
		}
		log.Info("job done", "ms", time.Since(t0).Milliseconds())
	case ctx.Err() != nil:
		// Interrupted by shutdown: put it back without counting the attempt.
		outcome = "interrupted"
		if !r.writeClaim(bg, job, `UPDATE jobs SET status = 'queued', attempts = attempts - 1, locked_until = NULL, updated_at = now()
			WHERE id = $1 AND claim = $2 AND status = 'running'`) {
			return
		}
		log.Warn("job interrupted by shutdown, re-queued")
	default:
		var perm permanentError
		if errors.As(err, &perm) || job.Attempts >= job.MaxAttempts {
			outcome = "dead"
			if !r.writeClaim(bg, job, `UPDATE jobs SET status = 'dead', locked_until = NULL, last_error = $3, updated_at = now()
				WHERE id = $1 AND claim = $2 AND status = 'running'`, err.Error()) {
				return
			}
			log.Error("job dead", "err", err)
			r.notifyDead(bg, *job, err)
		} else {
			outcome = "retry"
			delay := 2*time.Second + resilience.Backoff(2*time.Second, 5*time.Minute, job.Attempts)
			if !r.writeClaim(bg, job, `UPDATE jobs SET status = 'queued', locked_until = NULL, last_error = $3, run_after = now() + $4::interval, updated_at = now()
				WHERE id = $1 AND claim = $2 AND status = 'running'`, err.Error(), fmt.Sprintf("%d milliseconds", delay.Milliseconds())) {
				return
			}
			log.Warn("job failed, will retry", "err", err, "in", delay.String())
		}
	}
	if r.Hooks.OnDone != nil {
		r.Hooks.OnDone(job.Kind, time.Since(t0), outcome)
	}
}

func (r *Runner) handlerContext(ctx context.Context, kind string) (context.Context, context.CancelFunc) {
	timeout := r.JobTimeout
	if override, ok := r.KindTimeouts[kind]; ok {
		timeout = override
	}
	if timeout > 0 {
		return context.WithTimeout(ctx, timeout)
	}
	return context.WithCancel(ctx)
}

func (r *Runner) renewLease(ctx context.Context, job *Job, cancel context.CancelFunc) {
	t := time.NewTicker(r.Lease / 3)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			if !r.writeClaim(ctx, job, `UPDATE jobs SET locked_until = now() + $3::interval
				WHERE id = $1 AND claim = $2 AND status = 'running'`, fmt.Sprintf("%d milliseconds", r.Lease.Milliseconds())) {
				cancel()
				return
			}
		}
	}
}

func (r *Runner) writeClaim(ctx context.Context, job *Job, query string, args ...any) bool {
	tag, err := r.Pool.Exec(ctx, query, append([]any{job.ID, job.Claim}, args...)...)
	log := r.Log.With("job_id", job.ID, "kind", job.Kind, "claim", job.Claim)
	if err != nil {
		log.Error("update job claim", "err", err)
		return false
	}
	if tag.RowsAffected() == 0 {
		log.Warn("lost lease")
		return false
	}
	return true
}

func (r *Runner) notifyDead(ctx context.Context, job Job, err error) {
	if r.Hooks.OnDead == nil {
		return
	}
	defer func() {
		if p := recover(); p != nil {
			r.Log.Error("dead-letter hook panic", "job_id", job.ID, "panic", p)
		}
	}()
	r.Hooks.OnDead(ctx, job, err)
}

func safeCall(ctx context.Context, h Handler, j Job) (err error) {
	defer func() {
		if p := recover(); p != nil {
			err = fmt.Errorf("panic: %v", p)
		}
	}()
	return h(ctx, j)
}

// ErrYield schedules another bounded slice without consuming a retry.
var ErrYield = errors.New("job yielded at durable checkpoint")
