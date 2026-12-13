// Package resilience wraps outbound HTTP calls with the reliability patterns
// Skewer needs for third-party APIs: per-attempt timeouts, retries with
// exponential backoff and full jitter, Retry-After handling for 429, and a
// circuit breaker per upstream.
package resilience

import (
	"context"
	"errors"
	"fmt"
	"io"
	"math/rand/v2"
	"net/http"
	"strconv"
	"sync"
	"time"
)

// ErrCircuitOpen is returned without calling upstream while the breaker is open.
var ErrCircuitOpen = errors.New("circuit open: upstream is failing, try again shortly")

// StatusError is a non-retryable HTTP error from upstream.
type StatusError struct {
	Code int
	Body string
}

func (e *StatusError) Error() string { return fmt.Sprintf("upstream status %d: %s", e.Code, e.Body) }

// Breaker is a small three-state circuit breaker.
// Closed: calls pass. After Threshold consecutive failures it opens.
// Open: calls fail fast for Cooldown. Then half-open: one trial call; success
// closes it, failure opens it again.
type Breaker struct {
	Name      string
	Threshold int
	Cooldown  time.Duration
	OnChange  func(name, state string)

	mu       sync.Mutex
	failures int
	openedAt time.Time
	state    string // "closed", "open", "half-open"
	trial    bool
}

func NewBreaker(name string, threshold int, cooldown time.Duration) *Breaker {
	return &Breaker{Name: name, Threshold: threshold, Cooldown: cooldown, state: "closed"}
}

func (b *Breaker) setState(s string) {
	if b.state != s {
		b.state = s
		if b.OnChange != nil {
			b.OnChange(b.Name, s)
		}
	}
}

// Allow reports whether a call may go through now.
func (b *Breaker) Allow() bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	switch b.state {
	case "open":
		if time.Since(b.openedAt) < b.Cooldown {
			return false
		}
		b.setState("half-open")
		b.trial = true
		return true
	case "half-open":
		if b.trial {
			return false // one trial at a time
		}
		b.trial = true
		return true
	default:
		return true
	}
}

// Record reports the outcome of an allowed call.
func (b *Breaker) Record(ok bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.trial = false
	if ok {
		b.failures = 0
		b.setState("closed")
		return
	}
	b.failures++
	if b.state == "half-open" || b.failures >= b.Threshold {
		b.openedAt = time.Now()
		b.setState("open")
	}
}

// State returns "closed", "open" or "half-open".
func (b *Breaker) State() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.state
}

// Client is an HTTP client with retries and a breaker.
type Client struct {
	HTTP           *http.Client
	Breaker        *Breaker
	MaxAttempts    int
	BaseBackoff    time.Duration
	MaxBackoff     time.Duration
	AttemptTimeout time.Duration // 0 = no per-attempt timeout (use for streams)
	UserAgent      string
	sleep          func(context.Context, time.Duration) error
}

func NewClient(name, userAgent string) *Client {
	return &Client{
		HTTP:        &http.Client{Transport: http.DefaultTransport},
		Breaker:     NewBreaker(name, 5, 30*time.Second),
		MaxAttempts: 4,
		BaseBackoff: 500 * time.Millisecond,
		MaxBackoff:  20 * time.Second,
		UserAgent:   userAgent,
		sleep:       sleepCtx,
	}
}

func sleepCtx(ctx context.Context, d time.Duration) error {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

// Backoff returns the full-jitter delay for attempt n (0-based):
// a random duration in [0, min(max, base * 2^n)].
func Backoff(base, max time.Duration, n int) time.Duration {
	d := base << n
	if d <= 0 || d > max {
		d = max
	}
	return time.Duration(rand.Int64N(int64(d) + 1))
}

func retryable(code int) bool {
	return code == http.StatusTooManyRequests || code >= 500
}

// Do sends the request built by newReq, retrying on network errors, 429 and
// 5xx. On success the caller must close the response body. newReq is called
// once per attempt so the body can be rebuilt.
func (c *Client) Do(ctx context.Context, newReq func(ctx context.Context) (*http.Request, error)) (*http.Response, error) {
	if c.sleep == nil {
		c.sleep = sleepCtx
	}
	var lastErr error
	for attempt := 0; attempt < c.MaxAttempts; attempt++ {
		if !c.Breaker.Allow() {
			return nil, ErrCircuitOpen
		}
		actx, cancel := ctx, context.CancelFunc(func() {})
		if c.AttemptTimeout > 0 {
			actx, cancel = context.WithTimeout(ctx, c.AttemptTimeout)
		}
		req, err := newReq(actx)
		if err != nil {
			cancel()
			return nil, err
		}
		if c.UserAgent != "" {
			req.Header.Set("User-Agent", c.UserAgent)
		}
		resp, err := c.HTTP.Do(req)
		var wait time.Duration
		switch {
		case err != nil:
			cancel()
			c.Breaker.Record(false)
			if ctx.Err() != nil {
				return nil, ctx.Err()
			}
			lastErr = err
		case retryable(resp.StatusCode):
			body, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
			resp.Body.Close()
			cancel()
			// A 429 means we are too fast, not that upstream is broken.
			c.Breaker.Record(resp.StatusCode == http.StatusTooManyRequests)
			lastErr = &StatusError{Code: resp.StatusCode, Body: string(body)}
			if ra := resp.Header.Get("Retry-After"); ra != "" {
				if secs, perr := strconv.Atoi(ra); perr == nil {
					wait = time.Duration(secs) * time.Second
				}
			} else if resp.StatusCode == http.StatusTooManyRequests {
				// Lichess asks clients to wait a full minute after a 429.
				wait = 60 * time.Second
			}
		case resp.StatusCode >= 400:
			body, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
			resp.Body.Close()
			cancel()
			c.Breaker.Record(true) // upstream is healthy; the request was wrong
			return nil, &StatusError{Code: resp.StatusCode, Body: string(body)}
		default:
			c.Breaker.Record(true)
			resp.Body = &cancelOnClose{ReadCloser: resp.Body, cancel: cancel}
			return resp, nil
		}
		if attempt == c.MaxAttempts-1 {
			break
		}
		if wait == 0 {
			wait = Backoff(c.BaseBackoff, c.MaxBackoff, attempt)
		}
		if err := c.sleep(ctx, wait); err != nil {
			return nil, err
		}
	}
	return nil, fmt.Errorf("giving up after %d attempts: %w", c.MaxAttempts, lastErr)
}

type cancelOnClose struct {
	io.ReadCloser
	cancel context.CancelFunc
}

func (c *cancelOnClose) Close() error {
	err := c.ReadCloser.Close()
	c.cancel()
	return err
}
