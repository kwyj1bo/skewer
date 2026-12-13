package scout

// The deep check is the second stage of a scout. The first stage judges every
// move at a shallow depth (ANALYSIS_DEPTH, 12 by default) because it has to
// look at tens of thousands of positions. A depth-12 search misjudges some
// positions, and the report's mistake cards and training puzzles are the
// places a user looks closely. So after the report is ready, a background job
// re-searches only those positions, deeper and with several lines:
//
//   - a reported mistake is kept as "confirmed" only if it still costs at
//     least the mistake threshold at the deep depth; the rest are listed as
//     refuted, so the UI can hide or flag them;
//   - every confirmed mistake becomes a training puzzle: the position after
//     the opponent's mistake, where the user must find the move that punishes
//     it. Every engine line that keeps nearly the same winning chances as the
//     best one is accepted, so a puzzle never pretends one move is the only
//     answer when several win.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/notnil/chess"
	"golang.org/x/sync/errgroup"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/report"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

const KindDeep = "scout.deep"

// Puzzle acceptance, on the [-1, 1] winning-chances scale (Lichess's curve).
const (
	// A move is a solution if it keeps the solver's winning chances within
	// this much of the best line. 0.1 is Lichess's inaccuracy threshold: a
	// move that loses less than an inaccuracy still solves the puzzle.
	SolutionMargin = 0.1
	// The best line must leave the solver clearly better (about +1.7 pawns),
	// or there is nothing to find.
	MinSolverChances = 0.3
	// The puzzle is "unique" when the second line is worse than the best by
	// at least this much: the solver has to find one specific move.
	UniqueGap = 0.2
	// Lines searched in the position after the mistake.
	puzzleLines = 3
)

// DeepResult is written into the report under "deep".
type DeepResult struct {
	Depth     int          `json:"depth"`
	Engine    string       `json:"engine"`
	Checked   int          `json:"checked"`
	Confirmed int          `json:"confirmed"`
	Refuted   []RefutedRef `json:"refuted"`
	// Checks has the deep judgement of every checked mistake, refuted or not,
	// so the UI can show deep severity and scores instead of the shallow ones.
	Checks []CheckedMistake `json:"checks"`
	// Failed counts mistakes whose positions could not be searched.
	Failed  int       `json:"failed"`
	Puzzles []Puzzle  `json:"puzzles"`
	Seconds float64   `json:"seconds"`
	At      time.Time `json:"at"`
}

// CheckedMistake is one reported mistake judged again at the deep depth.
// Scores are centipawns from the mover's (the scouted player's) side.
type CheckedMistake struct {
	GameID     int64   `json:"gameId"`
	Ply        int     `json:"ply"`
	Confirmed  bool    `json:"confirmed"`
	Judgement  string  `json:"judgement"` // blunder, mistake, inaccuracy or "" at the deep depth
	WinDrop    float64 `json:"winDrop"`
	EvalBefore int     `json:"evalBefore"`
	EvalAfter  int     `json:"evalAfter"`
	Best       string  `json:"best,omitempty"` // the deep search's move in the position before
	BestUCI    string  `json:"bestUci,omitempty"`
}

// RefutedRef is a reported mistake the deep search does not support.
type RefutedRef struct {
	GameID  int64   `json:"gameId"`
	Ply     int     `json:"ply"`
	WinDrop float64 `json:"winDrop"` // the drop at the deep depth
}

// PuzzleMove is one accepted answer, scored from the solver's point of view.
type PuzzleMove struct {
	UCI       string   `json:"uci"`
	SAN       string   `json:"san"`
	CP        int      `json:"cp"`
	Mate      *int     `json:"mate,omitempty"`
	Chances   float64  `json:"chances"` // [-1, 1]
	LineSAN   []string `json:"lineSan"`
	LineUCI   []string `json:"lineUci"`
	IsCapture bool     `json:"capture"`
	IsCheck   bool     `json:"check"`
}

// Puzzle is a position right after one of the opponent's confirmed mistakes.
type Puzzle struct {
	ID          string       `json:"id"` // gameId-ply
	GameID      int64        `json:"gameId"`
	Ply         int          `json:"ply"`
	GameURL     string       `json:"gameUrl"`
	Opening     string       `json:"opening"`
	Phase       string       `json:"phase"`
	FENBefore   string       `json:"fenBefore"` // before their mistake
	FEN         string       `json:"fen"`       // after it: the solver is to move
	SolverColor string       `json:"solverColor"`
	TheirMove   string       `json:"theirMove"` // SAN of the mistake
	TheirUCI    string       `json:"theirUci"`
	MoveNumber  string       `json:"moveNumber"`
	Judgement   string       `json:"judgement"`
	WinDrop     float64      `json:"winDrop"` // deep
	Solutions   []PuzzleMove `json:"solutions"`
	// Refuted are engine lines that are clearly worse than the best: playing
	// one lets the opponent off the hook. Shown as feedback, never as the
	// only wrong answers (any other move is judged by a fresh search).
	Others     []PuzzleMove `json:"others"`
	Unique     bool         `json:"unique"`
	Difficulty string       `json:"difficulty"` // easy, medium, hard (see difficulty)
}

// Analyser is the part of the engine pool the deep check needs.
type Analyser interface {
	Analyse(ctx context.Context, fen string, lim engine.Limits) ([]engine.Line, error)
}

// LineCache stores multi-line results by position and search settings.
type LineCache interface {
	Lines(ctx context.Context, hash int64, depth, multiPV int, engine string) ([]store.EngineLine, error)
	PutLines(ctx context.Context, hash int64, depth, multiPV int, engine string, lines []store.EngineLine) error
}

// Deep runs the deep check; Service wires it to the queue.
type Deep struct {
	Engine  Analyser
	Name    string // engine version, part of the cache key
	Cache   LineCache
	Depth   int
	Workers int
}

func (d *Deep) lines(ctx context.Context, fen string, multiPV int) ([]store.EngineLine, error) {
	pos, err := chessx.ParseFEN(fen)
	if err != nil {
		return nil, err
	}
	h := chessx.HashKey(pos)
	if d.Cache != nil {
		if ls, err := d.Cache.Lines(ctx, h, d.Depth, multiPV, d.Name); err == nil {
			return ls, nil
		} else if !errors.Is(err, store.ErrNotFound) {
			return nil, err
		}
	}
	raw, err := d.Engine.Analyse(ctx, fen, engine.Limits{Depth: d.Depth, MultiPV: multiPV})
	if err != nil {
		return nil, err
	}
	out := make([]store.EngineLine, 0, len(raw))
	for _, l := range raw {
		out = append(out, store.EngineLine{Move: l.Move, CP: l.Eval.WhiteCP(), Mate: l.Eval.Mate, PV: l.PV, Depth: l.Depth})
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("no engine lines for %s", fen)
	}
	if d.Cache != nil {
		if err := d.Cache.PutLines(ctx, h, d.Depth, multiPV, d.Name, out); err != nil {
			return nil, err
		}
	}
	return out, nil
}

func evalOf(l store.EngineLine) chessx.Eval { return chessx.Eval{CP: l.CP, Mate: l.Mate} }

// Run checks the report's mistakes and builds puzzles from the confirmed ones.
// A position that cannot be searched is counted in Failed; if most of them
// fail, Run returns an error so the queue retries instead of storing a
// result that looks complete.
func (d *Deep) Run(ctx context.Context, mistakes []report.MistakeOut) (DeepResult, error) {
	t0 := time.Now()
	res := DeepResult{Depth: d.Depth, Engine: d.Name, Refuted: []RefutedRef{}, Checks: []CheckedMistake{}, Puzzles: []Puzzle{}}
	type outcome struct {
		idx    int
		check  CheckedMistake
		puzzle *Puzzle
	}
	var mu sync.Mutex
	var outs []outcome
	var failed int
	var lastErr error
	work := make(chan int)
	g, gctx := errgroup.WithContext(ctx)
	for range max(1, d.Workers) {
		g.Go(func() error {
			for i := range work {
				c, pz, err := d.check(gctx, mistakes[i])
				mu.Lock()
				if err != nil {
					if gctx.Err() != nil {
						mu.Unlock()
						return gctx.Err()
					}
					failed++
					lastErr = err
				} else {
					outs = append(outs, outcome{idx: i, check: c, puzzle: pz})
				}
				mu.Unlock()
			}
			return nil
		})
	}
	g.Go(func() error {
		defer close(work)
		for i := range mistakes {
			select {
			case work <- i:
			case <-gctx.Done():
				return gctx.Err()
			}
		}
		return nil
	})
	if err := g.Wait(); err != nil {
		return res, err
	}
	if failed > 0 && failed*2 >= len(mistakes) {
		return res, fmt.Errorf("deep check failed on %d of %d mistakes: %w", failed, len(mistakes), lastErr)
	}
	res.Failed = failed
	// Keep the report's order (largest drop first), whatever order workers finished in.
	sort.Slice(outs, func(a, b int) bool { return outs[a].idx < outs[b].idx })
	for _, o := range outs {
		res.Checked++
		res.Checks = append(res.Checks, o.check)
		if !o.check.Confirmed {
			res.Refuted = append(res.Refuted, RefutedRef{GameID: o.check.GameID, Ply: o.check.Ply, WinDrop: o.check.WinDrop})
			continue
		}
		res.Confirmed++
		if o.puzzle != nil {
			res.Puzzles = append(res.Puzzles, *o.puzzle)
		}
	}
	res.Seconds = time.Since(t0).Seconds()
	res.At = time.Now().UTC()
	return res, nil
}

// check re-judges one mistake at the deep depth and, if it holds, builds the
// puzzle that punishes it.
func (d *Deep) check(ctx context.Context, m report.MistakeOut) (CheckedMistake, *Puzzle, error) {
	c := CheckedMistake{GameID: m.GameID, Ply: m.Ply}
	if m.FEN == "" || m.PlayedUCI == "" {
		return c, nil, errors.New("mistake without a position")
	}
	before, err := chessx.ParseFEN(m.FEN)
	if err != nil {
		return c, nil, err
	}
	plies, err := chessx.ReplayUCI(before, []string{m.PlayedUCI})
	if err != nil || len(plies) != 1 {
		return c, nil, fmt.Errorf("replay %s: %v", m.PlayedUCI, err)
	}
	fenAfter := plies[0].FENAfter
	moverWhite := m.PlayerColor == "white"

	lb, err := d.lines(ctx, m.FEN, 1)
	if err != nil {
		return c, nil, err
	}
	after, err := chessx.ParseFEN(fenAfter)
	if err != nil {
		return c, nil, err
	}
	var la []store.EngineLine
	var evAfter chessx.Eval
	if len(after.ValidMoves()) == 0 {
		// Their move ended the game. Mate by the mover is the best result,
		// stalemate is a draw; either way it is judged like any other move.
		if after.Status() == chess.Checkmate {
			one := 1
			if !moverWhite {
				one = -1
			}
			evAfter = chessx.Eval{Mate: &one}
		}
	} else {
		la, err = d.lines(ctx, fenAfter, puzzleLines)
		if err != nil {
			return c, nil, err
		}
		evAfter = evalOf(la[0])
	}
	evBefore := evalOf(lb[0])
	drop := chessx.MoverDrop(evBefore, evAfter, moverWhite)
	j := chessx.Judge(drop)
	sign := 1
	if !moverWhite {
		sign = -1
	}
	c.WinDrop, c.Judgement = round3(drop), string(j)
	c.EvalBefore, c.EvalAfter = sign*evBefore.WhiteCP(), sign*evAfter.WhiteCP()
	if lb[0].Move != "" && lb[0].Move != m.PlayedUCI {
		if san, err := chessx.UCIToSAN(before, lb[0].Move); err == nil {
			c.Best, c.BestUCI = san, lb[0].Move
		}
	}
	c.Confirmed = j == chessx.JudgementMistake || j == chessx.JudgementBlunder
	if !c.Confirmed || len(la) == 0 {
		return c, nil, nil
	}
	pz := BuildPuzzle(m, fenAfter, la, !moverWhite)
	if pz != nil {
		pz.Judgement = string(j)
		pz.WinDrop = round3(drop)
	}
	return c, pz, nil
}

func round3(x float64) float64 { return float64(int(x*1000+0.5)) / 1000 }

// BuildPuzzle turns the lines of the position after a mistake into a puzzle
// for the side to move, or nil if the position has nothing to find.
func BuildPuzzle(m report.MistakeOut, fen string, lines []store.EngineLine, solverWhite bool) *Puzzle {
	pos, err := chessx.ParseFEN(fen)
	if err != nil || len(lines) == 0 {
		return nil
	}
	mv := func(l store.EngineLine) (PuzzleMove, bool) {
		// A PV may end in a move the library rejects; keep the legal prefix.
		plies, _ := chessx.ReplayUCI(pos, l.PV)
		if len(plies) == 0 {
			return PuzzleMove{}, false
		}
		e := evalOf(l)
		ch := chessx.WinningChances(e)
		cp := e.WhiteCP()
		var mate *int
		if l.Mate != nil {
			v := *l.Mate
			mate = &v
		}
		if !solverWhite {
			ch, cp = -ch, -cp
			if mate != nil {
				v := -*mate
				mate = &v
			}
		}
		pm := PuzzleMove{UCI: plies[0].UCI, SAN: plies[0].SAN, CP: cp, Mate: mate, Chances: round3(ch),
			IsCapture: strings.Contains(plies[0].SAN, "x"), IsCheck: strings.ContainsAny(plies[0].SAN, "+#")}
		for _, p := range plies {
			pm.LineSAN = append(pm.LineSAN, p.SAN)
			pm.LineUCI = append(pm.LineUCI, p.UCI)
		}
		return pm, true
	}
	var all []PuzzleMove
	for _, l := range lines {
		if pm, ok := mv(l); ok {
			all = append(all, pm)
		}
	}
	if len(all) == 0 {
		return nil
	}
	best := all[0]
	for _, pm := range all[1:] {
		if pm.Chances > best.Chances {
			best = pm
		}
	}
	if best.Chances < MinSolverChances {
		return nil
	}
	pz := &Puzzle{
		ID: fmt.Sprintf("%d-%d", m.GameID, m.Ply), GameID: m.GameID, Ply: m.Ply, GameURL: m.GameURL,
		Opening: m.Opening, Phase: m.Phase, FENBefore: m.FEN, FEN: fen, TheirMove: m.Played, TheirUCI: m.PlayedUCI,
		MoveNumber: m.MoveNumber, SolverColor: "black", Others: []PuzzleMove{},
	}
	if solverWhite {
		pz.SolverColor = "white"
	}
	second := -2.0
	for _, pm := range all {
		if best.Chances-pm.Chances <= SolutionMargin {
			pz.Solutions = append(pz.Solutions, pm)
		} else {
			pz.Others = append(pz.Others, pm)
			second = max(second, pm.Chances)
		}
	}
	// With fewer lines than asked for, the position had fewer legal moves:
	// every move was searched, so "unique" can be decided from the lines.
	pz.Unique = len(pz.Solutions) == 1 && (second == -2.0 && len(all) < puzzleLines || best.Chances-second >= UniqueGap)
	pz.Difficulty = difficulty(pz)
	return pz
}

// difficulty is a rough, explainable label, not a puzzle rating:
//   - easy: mate in one, or several winning moves where the best is a capture or check;
//   - hard: one winning move and it is quiet (no capture, no check);
//   - medium: everything else.
func difficulty(p *Puzzle) string {
	b := p.Solutions[0]
	forcing := b.IsCapture || b.IsCheck
	switch {
	case b.Mate != nil && *b.Mate == 1:
		return "easy"
	case len(p.Solutions) > 1 && forcing:
		return "easy"
	case p.Unique && !forcing:
		return "hard"
	default:
		return "medium"
	}
}

// ---------- queue wiring ----------

func (s *Service) handleDeep(ctx context.Context, job queue.Job) error {
	if s.Deep == nil {
		return nil
	}
	p, err := decode(job)
	if err != nil {
		return err
	}
	sc, err := s.Store.Scout(ctx, p.ScoutID)
	if errors.Is(err, store.ErrNotFound) {
		return queue.Permanent(err)
	} else if err != nil {
		return err
	}
	if sc.Status != "done" || len(sc.Report) == 0 {
		return nil
	}
	var rep struct {
		Mistakes []report.MistakeOut `json:"mistakes"`
	}
	if err := json.Unmarshal(sc.Report, &rep); err != nil {
		return queue.Permanent(err)
	}
	res, err := s.Deep.Run(ctx, rep.Mistakes)
	if err != nil {
		return err
	}
	s.Log.Info("deep check done", "scout", sc.ID, "checked", res.Checked, "confirmed", res.Confirmed,
		"refuted", len(res.Refuted), "puzzles", len(res.Puzzles), "seconds", res.Seconds)
	return store.SetReportKey(ctx, s.Store.Pool, sc.ID, "deep", res)
}

// EnqueueDeep queues the deep check of a finished scout (deduplicated).
func EnqueueDeep(ctx context.Context, q queue.Querier, scoutID string) (int64, error) {
	return queue.Enqueue(ctx, q, KindDeep, Payload{ScoutID: scoutID},
		queue.Options{Priority: 110, DedupeKey: KindDeep + ":" + scoutID, MaxAttempts: 3})
}
