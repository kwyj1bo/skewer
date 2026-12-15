// Package engine runs Stockfish processes over UCI and pools them.
//
// Skewer keeps two pools (a bulkhead): a small interactive pool for requests
// a person is waiting on, and a larger batch pool for scout analysis, so a big
// batch job can never starve interactive requests.
package engine

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
)

// Limits bounds one search. Depth wins if both are set and depth is reached first.
type Limits struct {
	Depth       int
	MoveTimeMS  int
	MultiPV     int
	SearchMoves []string // Legal UCI root moves; empty searches all legal moves.
	Nodes       int      // Fixed-node calibration searches start from a fresh engine state.
}

// Line is one principal variation, scored from White's point of view.
type Line struct {
	Move  string      `json:"move"`
	Eval  chessx.Eval `json:"-"`
	CP    int         `json:"cp"`
	Mate  *int        `json:"mate,omitempty"`
	PV    []string    `json:"pv"`
	Depth int         `json:"depth"`
}

var ErrEngineDead = errors.New("engine process died")

// process is one Stockfish instance. It is not safe for concurrent use; the
// pool hands it to one caller at a time.
type process struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	lines  chan string
	done   chan struct{}
	hashMB int
	name   string // "id name" from the UCI handshake, e.g. "Stockfish 17.1"
}

func start(path string, hashMB int) (*process, error) {
	cmd := exec.Command(path)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("start stockfish: %w", err)
	}
	p := &process{cmd: cmd, stdin: stdin, lines: make(chan string, 256), done: make(chan struct{}), hashMB: hashMB}
	go func() {
		sc := bufio.NewScanner(stdout)
		sc.Buffer(make([]byte, 0, 64<<10), 1<<20)
		for sc.Scan() {
			p.lines <- sc.Text()
		}
		close(p.done)
	}()
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	p.send("uci")
	if err := p.handshake(ctx); err != nil {
		p.kill()
		return nil, err
	}
	p.send("setoption name Threads value 1")
	p.send(fmt.Sprintf("setoption name Hash value %d", hashMB))
	p.send("isready")
	if err := p.waitFor(ctx, "readyok"); err != nil {
		p.kill()
		return nil, err
	}
	return p, nil
}

func (p *process) send(cmd string) { fmt.Fprintln(p.stdin, cmd) }

// handshake waits for "uciok" and records the engine's name on the way, so
// cached analysis can say which engine produced it.
func (p *process) handshake(ctx context.Context) error {
	for {
		select {
		case l := <-p.lines:
			if name, ok := strings.CutPrefix(l, "id name "); ok {
				p.name = strings.TrimSpace(name)
			}
			if strings.HasPrefix(l, "uciok") {
				return nil
			}
		case <-p.done:
			return ErrEngineDead
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

func (p *process) waitFor(ctx context.Context, token string) error {
	for {
		select {
		case l := <-p.lines:
			if strings.HasPrefix(l, token) {
				return nil
			}
		case <-p.done:
			return ErrEngineDead
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

func (p *process) kill() {
	_ = p.cmd.Process.Kill()
	_ = p.cmd.Wait()
}

// analyse runs one search. If ctx ends early it sends "stop" and returns the
// best lines found so far.
func (p *process) analyse(ctx context.Context, fen string, lim Limits) ([]Line, error) {
	pos, err := chessx.ParseFEN(fen)
	if err != nil {
		return nil, err
	}
	searchMoves, err := ValidateSearchMoves(pos, lim.SearchMoves)
	if err != nil {
		return nil, err
	}
	whiteToMove := pos.Turn().String() == "w"
	mpv := lim.MultiPV
	if mpv < 1 {
		mpv = 1
	}
	if len(searchMoves) > 0 && mpv > len(searchMoves) {
		mpv = len(searchMoves)
	}
	if lim.Nodes < 0 || lim.Nodes > 300000 {
		return nil, errors.New("nodes must be between 0 and 300000")
	}
	if lim.Nodes > 0 {
		// Match the calibration worker, independent of previous searches.
		p.send("setoption name Hash value 16")
		p.send("ucinewgame")
		p.send("isready")
		if err := p.waitFor(ctx, "readyok"); err != nil {
			return nil, err
		}
		defer p.send(fmt.Sprintf("setoption name Hash value %d", p.hashMB))
	}
	p.send(fmt.Sprintf("setoption name MultiPV value %d", mpv))
	p.send("position fen " + chessx.FullFEN(chessx.NormalizeFEN(fen)))
	goCmd := "go"
	if lim.Depth > 0 {
		goCmd += " depth " + strconv.Itoa(lim.Depth)
	}
	if lim.MoveTimeMS > 0 && lim.Nodes == 0 {
		goCmd += " movetime " + strconv.Itoa(lim.MoveTimeMS)
	}
	if lim.Nodes > 0 {
		goCmd += " nodes " + strconv.Itoa(lim.Nodes)
	}
	if lim.Depth == 0 && lim.MoveTimeMS == 0 && lim.Nodes == 0 {
		goCmd += " depth 12"
	}
	if len(searchMoves) > 0 {
		goCmd += " searchmoves " + strings.Join(searchMoves, " ")
	}
	p.send(goCmd)

	best := map[int]Line{}
	byMove := map[string]Line{}
	stopped := false
	for {
		select {
		case l := <-p.lines:
			if strings.HasPrefix(l, "bestmove") {
				if lim.Nodes > 0 && stopped {
					return nil, errors.New("calibration search interrupted before completion")
				}
				out := completeLines(best, byMove, mpv)
				if len(out) == 0 {
					// No info lines (e.g. mate or stalemate on the board).
					f := strings.Fields(l)
					if len(f) >= 2 && f[1] != "(none)" {
						out = append(out, Line{Move: f[1], PV: []string{f[1]}})
					}
				}
				if stopped && ctx.Err() != nil && len(out) == 0 {
					return nil, ctx.Err()
				}
				return out, nil
			}
			if idx, ln, ok := parseInfo(l, whiteToMove); ok {
				best[idx] = ln
				byMove[ln.Move] = ln
			}
		case <-p.done:
			return nil, ErrEngineDead
		case <-ctx.Done():
			if !stopped {
				stopped = true
				p.send("stop")
				// Give the engine a moment to answer "bestmove".
				var cancel context.CancelFunc
				ctx, cancel = context.WithTimeout(context.Background(), 2*time.Second)
				defer cancel()
				continue
			}
			return nil, ErrEngineDead // did not answer stop in time
		}
	}
}

// collect turns the latest line per MultiPV slot into the result. A search
// that stops partway through a depth leaves slots from two depths: slot 1 may
// already hold the new best move while slot 2 still holds the same move from
// the previous depth. Lines at the depth of slot 1 come first; an older line
// fills a missing slot only if its first move is not listed yet.
func collect(best map[int]Line, mpv int) []Line {
	out := make([]Line, 0, mpv)
	seen := map[string]bool{}
	top, ok := best[1]
	if !ok {
		return out
	}
	for pass := 0; pass < 2; pass++ {
		for i := 1; i <= mpv; i++ {
			ln, ok := best[i]
			if !ok || seen[ln.Move] || (pass == 0) != (ln.Depth >= top.Depth) {
				continue
			}
			seen[ln.Move] = true
			out = append(out, ln)
		}
	}
	return out
}

// parseInfo reads a UCI "info ... score ... pv ..." line. Stockfish scores
// from the side to move; Skewer stores everything from White's view.
func parseInfo(l string, whiteToMove bool) (int, Line, bool) {
	if !strings.HasPrefix(l, "info ") || !strings.Contains(l, " pv ") || strings.Contains(l, "lowerbound") || strings.Contains(l, "upperbound") {
		return 0, Line{}, false
	}
	f := strings.Fields(l)
	idx := 1
	var ln Line
	hasScore := false
	for i := 0; i < len(f); i++ {
		switch f[i] {
		case "depth":
			if i+1 < len(f) {
				ln.Depth, _ = strconv.Atoi(f[i+1])
			}
		case "multipv":
			if i+1 < len(f) {
				idx, _ = strconv.Atoi(f[i+1])
			}
		case "score":
			if i+2 < len(f) {
				v, err := strconv.Atoi(f[i+2])
				if err != nil {
					return 0, Line{}, false
				}
				if !whiteToMove {
					v = -v
				}
				if f[i+1] == "mate" {
					ln.Eval.Mate = &v
				} else {
					ln.Eval.CP = v
				}
				hasScore = true
			}
		case "pv":
			ln.PV = append([]string(nil), f[i+1:]...)
			i = len(f)
		}
	}
	if !hasScore || len(ln.PV) == 0 {
		return 0, Line{}, false
	}
	ln.Move = ln.PV[0]
	ln.CP = ln.Eval.WhiteCP()
	ln.Mate = ln.Eval.Mate
	return idx, ln, true
}

// Pool is a fixed set of Stockfish processes.
type Pool struct {
	Name    string
	path    string
	hashMB  int
	ch      chan *process
	size    int
	mu      sync.Mutex
	closed  bool
	version string
	// OnSearch is called after each search with its duration (for metrics).
	OnSearch func(pool string, d time.Duration, err error)
}

// NewPool starts size processes of the engine at path.
func NewPool(name, path string, size, hashMB int) (*Pool, error) {
	if size < 1 {
		return nil, fmt.Errorf("pool %s: size must be >= 1", name)
	}
	p := &Pool{Name: name, path: path, hashMB: hashMB, ch: make(chan *process, size), size: size}
	for i := 0; i < size; i++ {
		proc, err := start(path, hashMB)
		if err != nil {
			p.Close()
			return nil, err
		}
		p.version = proc.name
		p.ch <- proc
	}
	return p, nil
}

// Size is the number of processes in the pool.
func (p *Pool) Size() int { return p.size }

// Version is the engine name the processes reported, e.g. "Stockfish 17.1".
func (p *Pool) Version() string { return p.version }

// Analyse waits for a free process (or ctx), runs the search and returns
// the process. A crashed process is replaced.
func (p *Pool) Analyse(ctx context.Context, fen string, lim Limits) ([]Line, error) {
	var proc *process
	select {
	case proc = <-p.ch:
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	t0 := time.Now()
	lines, err := proc.analyse(ctx, fen, lim)
	if errors.Is(err, ErrEngineDead) {
		proc.kill()
		if np, serr := start(p.path, p.hashMB); serr == nil {
			proc = np
		} else {
			// Put a dead slot back would block forever; retry start later.
			go p.refill()
			proc = nil
		}
	}
	if proc != nil {
		p.ch <- proc
	}
	if p.OnSearch != nil {
		p.OnSearch(p.Name, time.Since(t0), err)
	}
	return lines, err
}

func (p *Pool) refill() {
	for {
		p.mu.Lock()
		closed := p.closed
		p.mu.Unlock()
		if closed {
			return
		}
		if np, err := start(p.path, p.hashMB); err == nil {
			p.ch <- np
			return
		}
		time.Sleep(5 * time.Second)
	}
}

// Close stops every process.
func (p *Pool) Close() {
	p.mu.Lock()
	p.closed = true
	p.mu.Unlock()
	for {
		select {
		case proc := <-p.ch:
			proc.send("quit")
			proc.kill()
		default:
			return
		}
	}
}

// FindStockfish returns the engine path from config or PATH.
func FindStockfish(configured string) (string, error) {
	if configured != "" {
		return exec.LookPath(configured)
	}
	for _, c := range []string{"stockfish", "/opt/homebrew/bin/stockfish", "/usr/games/stockfish", "/usr/local/bin/stockfish"} {
		if p, err := exec.LookPath(c); err == nil {
			return p, nil
		}
	}
	return "", errors.New("stockfish not found: install it or set STOCKFISH_PATH")
}
