// Package report turns a player's games and the cached evals into the
// scouting report. It is a pure function of its input, so it is easy to test
// and cheap to rebuild.
package report

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/kwyj1bo/skewer/backend/internal/chessx"
	"github.com/kwyj1bo/skewer/backend/internal/sources"
	"github.com/kwyj1bo/skewer/backend/internal/store"
)

// Input is everything the builder needs.
type Input struct {
	Player    store.Player
	TimeClass string
	MaxGames  int
	Games     []store.Game // newest first, with moves
	Evals     map[int64]chessx.Eval
	BestMoves map[int64]string // best UCI move per position, when known
	FENs      map[int64]string
	Now       time.Time
}

type Record struct {
	Games  int     `json:"games"`
	Wins   int     `json:"wins"`
	Draws  int     `json:"draws"`
	Losses int     `json:"losses"`
	Score  float64 `json:"score"` // (W + D/2) / games, the player's view
	// Wilson 95% interval for the score, so small samples are not overread.
	ScoreLow  float64 `json:"scoreLow"`
	ScoreHigh float64 `json:"scoreHigh"`
}

func (r *Record) add(points float64) {
	r.Games++
	switch points {
	case 1:
		r.Wins++
	case 0.5:
		r.Draws++
	default:
		r.Losses++
	}
}

func (r *Record) finish() {
	if r.Games == 0 {
		return
	}
	p := (float64(r.Wins) + 0.5*float64(r.Draws)) / float64(r.Games)
	r.Score = round3(p)
	lo, hi := Wilson(p, r.Games)
	r.ScoreLow, r.ScoreHigh = round3(lo), round3(hi)
}

// Wilson returns the 95% Wilson score interval for proportion p over n trials.
func Wilson(p float64, n int) (float64, float64) {
	if n == 0 {
		return 0, 1
	}
	const z = 1.959964
	nf := float64(n)
	den := 1 + z*z/nf
	centre := (p + z*z/(2*nf)) / den
	half := z * math.Sqrt(p*(1-p)/nf+z*z/(4*nf*nf)) / den
	return math.Max(0, centre-half), math.Min(1, centre+half)
}

// GapRecord is the player's record against one band of rating differences.
type GapRecord struct {
	Label  string `json:"label"` // e.g. "100+ higher"
	Record Record `json:"record"`
}

// gapBands are the opponent-minus-player rating bands, lowest first.
var gapBands = []struct {
	label  string
	lo, hi int // lo inclusive, hi exclusive
}{
	{"200+ lower", math.MinInt, -200},
	{"100–200 lower", -200, -100},
	{"within 100", -100, 101},
	{"100–200 higher", 101, 201},
	{"200+ higher", 201, math.MaxInt},
}

func gapBand(diff int) int {
	for i, b := range gapBands {
		if diff >= b.lo && diff < b.hi {
			return i
		}
	}
	return 2
}

type OpeningLine struct {
	Family   string   `json:"family"`
	Name     string   `json:"name"` // most common full name in the family
	ECO      string   `json:"eco"`
	Record   Record   `json:"record"`
	Accuracy *float64 `json:"accuracy,omitempty"`
	Sample   []string `json:"sampleGames"`
	accSum   float64
	accN     int
	names    map[string]int
}

type MoveShare struct {
	Move  string  `json:"move"`
	Games int     `json:"games"`
	Share float64 `json:"share"`
	Score float64 `json:"score"`
}

type Repertoire struct {
	FirstMoveAsWhite []MoveShare            `json:"firstMoveAsWhite"`
	RepliesAsBlack   map[string][]MoveShare `json:"repliesAsBlack"` // key: White's first move
}

type PhaseStats struct {
	Phase          string   `json:"phase"`
	Moves          int      `json:"moves"`
	Accuracy       *float64 `json:"accuracy,omitempty"`
	Inaccuracies   int      `json:"inaccuracies"`
	Mistakes       int      `json:"mistakes"`
	Blunders       int      `json:"blunders"`
	BlundersPer100 float64  `json:"blundersPer100"`
	ErrorsPer100   float64  `json:"errorsPer100"` // mistakes + blunders
	accSum         float64
}

type Clock struct {
	MovesWithClock         int     `json:"movesWithClock"`
	MovesUnderPressure     int     `json:"movesUnderPressure"`
	ErrorRateUnderPressure float64 `json:"errorRateUnderPressure"` // mistakes+blunders per move
	ErrorRateNormal        float64 `json:"errorRateNormal"`
	GamesInTimeTrouble     int     `json:"gamesInTimeTrouble"`
	LossesOnTime           int     `json:"lossesOnTime"`
	errPressure, errNormal int
}

type Conversion struct {
	WinningGames int      `json:"winningGames"` // reached +3 or better
	Converted    int      `json:"converted"`    // ...and won
	Rate         *float64 `json:"rate,omitempty"`
	LosingGames  int      `json:"losingGames"` // reached -3 or worse
	Saved        int      `json:"saved"`       // ...and drew or won
	SaveRate     *float64 `json:"saveRate,omitempty"`
}

type MistakeOut struct {
	GameID      int64   `json:"gameId"`
	GameURL     string  `json:"gameUrl"`
	Ply         int     `json:"ply"`
	MoveNumber  string  `json:"moveNumber"` // e.g. "23." or "23..."
	Hash        string  `json:"hash"`       // position before the move, as a decimal string
	FEN         string  `json:"fen"`
	Played      string  `json:"played"`
	PlayedUCI   string  `json:"playedUci"`
	Best        string  `json:"best,omitempty"`
	BestUCI     string  `json:"bestUci,omitempty"`
	Judgement   string  `json:"judgement"`
	WinDrop     float64 `json:"winDrop"`
	EvalBefore  int     `json:"evalBefore"` // centipawns, player's view
	EvalAfter   int     `json:"evalAfter"`
	Phase       string  `json:"phase"`
	ClockSecs   *int    `json:"clockSecs,omitempty"`
	Opening     string  `json:"opening"`
	PlayerColor string  `json:"playerColor"`
	OppRating   int     `json:"opponentRating"`
}

type Priority struct {
	YouPlay    string  `json:"youPlay"` // the colour the user will have
	Line       string  `json:"line"`
	Games      int     `json:"games"`
	Share      float64 `json:"share"`
	HisScore   float64 `json:"oppScore"`
	HisLow     float64 `json:"oppScoreLow"`
	HisHigh    float64 `json:"oppScoreHigh"`
	Confidence string  `json:"confidence"` // high, medium or low
	Value      float64 `json:"value"`
	Reason     string  `json:"reason"`
}

type Report struct {
	Version       int            `json:"version"`
	GeneratedAt   time.Time      `json:"generatedAt"`
	Player        store.Player   `json:"player"`
	TimeClass     string         `json:"timeClass"`
	GamesAnalysed int            `json:"gamesAnalysed"`
	GamesWithEval int            `json:"gamesWithEval"`
	// Coverage: the player's moves, and how many had engine scores on both
	// sides of the move. Judged numbers only describe the scored moves.
	PlayerMoves int `json:"playerMoves"`
	ScoredMoves int `json:"scoredMoves"`
	From          *time.Time     `json:"from,omitempty"`
	To            *time.Time     `json:"to,omitempty"`
	Overall       Record         `json:"overall"`
	AsWhite       Record         `json:"asWhite"`
	AsBlack       Record         `json:"asBlack"`
	AvgOppRating  int            `json:"avgOpponentRating"`
	// ByRatingGap splits results by the opponent's rating minus the player's
	// (both at the time of the game).
	ByRatingGap []GapRecord `json:"byRatingGap"`
	Accuracy      *float64       `json:"accuracy,omitempty"`
	OpeningsWhite []*OpeningLine `json:"openingsAsWhite"`
	OpeningsBlack []*OpeningLine `json:"openingsAsBlack"`
	Repertoire    Repertoire     `json:"repertoire"`
	Phases        []*PhaseStats  `json:"phases"`
	Clock         Clock          `json:"clock"`
	Conversion    Conversion     `json:"conversion"`
	Endings       map[string]int `json:"endings"`
	Mistakes      []MistakeOut   `json:"mistakes"`
	Priorities    []Priority     `json:"priorities"`
	Avoid         []Priority     `json:"avoid"`
	Insights      []string       `json:"insights"`
	// Tree is the opening tree of the report's games, one per colour the
	// player had: every line reached in at least TreeMinGames games, up to
	// TreePlies plies. Both sides' moves are in it.
	Tree *Trees `json:"tree,omitempty"`
	Patterns      any            `json:"patterns"` // null until the ML worker (ml.patterns) fills it in
	Deep          any            `json:"deep"`     // null until the scout.deep job fills it in
}

// Result is the report plus the judged moves to store.
type Result struct {
	Report   Report
	Mistakes []store.Mistake
}

func round3(x float64) float64 { return math.Round(x*1000) / 1000 }
func round1(x float64) float64 { return math.Round(x*10) / 10 }
func fp(x float64) *float64    { v := round1(x); return &v }

func points(result string, white bool) float64 {
	switch result {
	case "1/2-1/2":
		return 0.5
	case "1-0":
		if white {
			return 1
		}
	case "0-1":
		if !white {
			return 1
		}
	}
	return 0
}

// EndingKind normalises termination text from every source.
func EndingKind(term string) string {
	t := strings.ToLower(term)
	switch {
	case strings.Contains(t, "abandon"):
		return "abandoned"
	case strings.Contains(t, "mate") && !strings.Contains(t, "stalemate"):
		return "checkmate"
	case strings.Contains(t, "resign"):
		return "resignation"
	case strings.Contains(t, "time") || t == "outoftime":
		return "time"
	case t == "draw" || strings.Contains(t, "drawn") || strings.Contains(t, "stalemate") ||
		strings.Contains(t, "repetition") || strings.Contains(t, "agreement") || strings.Contains(t, "insufficient"):
		return "draw"
	case t == "":
		return "unknown"
	default:
		return "other"
	}
}

// Build computes the report.
func Build(in Input) Result {
	rep := Report{Version: 1, GeneratedAt: in.Now, Player: in.Player, TimeClass: in.TimeClass, Endings: map[string]int{}}
	pid := in.Player.ID
	phases := map[string]*PhaseStats{}
	for _, ph := range []chessx.Phase{chessx.PhaseOpening, chessx.PhaseMiddlegame, chessx.PhaseEndgame} {
		ps := &PhaseStats{Phase: string(ph)}
		phases[string(ph)] = ps
		rep.Phases = append(rep.Phases, ps)
	}
	openW, openB := map[string]*OpeningLine{}, map[string]*OpeningLine{}
	firstW := map[string]*Record{}
	repliesB := map[string]map[string]*Record{}
	var mistakes []store.Mistake
	var outs []MistakeOut
	trees := &Trees{White: newTreeNode(), Black: newTreeNode()}
	gaps := make([]Record, len(gapBands))
	var oppSum, oppN int
	var accTotal float64
	var accN int

	for _, g := range in.Games {
		white := g.WhiteID == pid
		if !white && g.BlackID != pid {
			continue
		}
		rep.GamesAnalysed++
		pts := points(g.Result, white)
		rep.Overall.add(pts)
		opp := g.BlackRating
		if !white {
			opp = g.WhiteRating
		}
		if opp > 0 {
			oppSum += opp
			oppN++
		}
		mine := g.WhiteRating
		if !white {
			mine = g.BlackRating
		}
		if opp > 0 && mine > 0 {
			gaps[gapBand(opp-mine)].add(pts)
		}
		if rep.To == nil || g.PlayedAt.After(*rep.To) {
			t := g.PlayedAt
			rep.To = &t
		}
		if rep.From == nil || g.PlayedAt.Before(*rep.From) {
			t := g.PlayedAt
			rep.From = &t
		}
		ending := EndingKind(g.Termination)
		rep.Endings[ending]++
		if ending == "time" && pts == 0 {
			rep.Clock.LossesOnTime++
		}

		// Openings and repertoire.
		family := chessx.OpeningFamily(g.Opening)
		book := openB
		if white {
			rep.AsWhite.add(pts)
			book = openW
		} else {
			rep.AsBlack.add(pts)
		}
		ol, ok := book[family]
		if !ok {
			ol = &OpeningLine{Family: family, ECO: g.ECO, names: map[string]int{}}
			book[family] = ol
		}
		ol.Record.add(pts)
		ol.names[g.Opening]++
		if len(ol.Sample) < 3 && g.URL != "" {
			ol.Sample = append(ol.Sample, g.URL)
		}
		if len(g.Moves) >= 1 && white {
			m := g.Moves[0].SAN
			if firstW[m] == nil {
				firstW[m] = &Record{}
			}
			firstW[m].add(pts)
		}
		if len(g.Moves) >= 2 && !white {
			w1, b1 := g.Moves[0].SAN, g.Moves[1].SAN
			if repliesB[w1] == nil {
				repliesB[w1] = map[string]*Record{}
			}
			if repliesB[w1][b1] == nil {
				repliesB[w1][b1] = &Record{}
			}
			repliesB[w1][b1].add(pts)
		}

		tree := trees.Black
		if white {
			tree = trees.White
		}
		tree.add(g, pts)

		// Move-by-move judgement.
		base := sources.BaseSeconds(g.TimeControl) * 100
		prevClock := base
		gameAccSum, gameAccN := 0.0, 0
		inTrouble := false
		best, worst := 0, 0
		haveEvals := false
		for _, m := range g.Moves {
			mine := m.WhiteMoved == white
			before, okB := in.Evals[m.HashBefore]
			after, okA := in.Evals[m.HashAfter]
			if okA && m.Ply > 10 {
				cp := after.WhiteCP()
				if !white {
					cp = -cp
				}
				best = max(best, cp)
				worst = min(worst, cp)
			}
			if !mine {
				continue
			}
			rep.PlayerMoves++
			clockBefore := prevClock
			if m.ClockCS != nil {
				prevClock = *m.ClockCS
			}
			ps := phases[m.Phase]
			if ps == nil {
				ps = phases[string(chessx.PhaseMiddlegame)]
			}
			if !okB || !okA {
				continue
			}
			haveEvals = true
			rep.ScoredMoves++
			drop := chessx.MoverDrop(before, after, white)
			j := chessx.Judge(drop)
			acc := chessx.MoveAccuracy(before, after, white)
			ps.Moves++
			ps.accSum += acc
			gameAccSum += acc
			gameAccN++
			isErr := j == chessx.JudgementMistake || j == chessx.JudgementBlunder
			switch j {
			case chessx.JudgementInaccuracy:
				ps.Inaccuracies++
			case chessx.JudgementMistake:
				ps.Mistakes++
			case chessx.JudgementBlunder:
				ps.Blunders++
			}
			// Time pressure: under 30 s, or under 10% of the starting clock.
			if base > 0 && m.ClockCS != nil && g.TimeClass != sources.TimeCorrespondence {
				rep.Clock.MovesWithClock++
				if clockBefore < 3000 || clockBefore*10 < base {
					rep.Clock.MovesUnderPressure++
					inTrouble = true
					if isErr {
						rep.Clock.errPressure++
					}
				} else if isErr {
					rep.Clock.errNormal++
				}
			}
			if j == chessx.JudgementNone {
				continue
			}
			bestUCI := in.BestMoves[m.HashBefore]
			mistakes = append(mistakes, store.Mistake{GameID: g.ID, Ply: m.Ply, MoverID: pid, HashBefore: m.HashBefore,
				Judgement: string(j), WinDrop: drop, PlayedUCI: m.UCI, BestUCI: bestUCI, Phase: m.Phase, ClockCS: m.ClockCS})
			if isErr {
				outs = append(outs, mistakeOut(in, g, m, white, before, after, drop, j, bestUCI, clockBefore, opp))
			}
		}
		if inTrouble {
			rep.Clock.GamesInTimeTrouble++
		}
		if haveEvals {
			rep.GamesWithEval++
			if best >= 300 {
				rep.Conversion.WinningGames++
				if pts == 1 {
					rep.Conversion.Converted++
				}
			}
			if worst <= -300 {
				rep.Conversion.LosingGames++
				if pts >= 0.5 {
					rep.Conversion.Saved++
				}
			}
		}
		if gameAccN > 0 {
			ga := gameAccSum / float64(gameAccN)
			accTotal += ga
			accN++
			ol.accSum += ga
			ol.accN++
		}
	}

	rep.ByRatingGap = make([]GapRecord, len(gapBands))
	for i := range gaps {
		gaps[i].finish()
		rep.ByRatingGap[i] = GapRecord{Label: gapBands[i].label, Record: gaps[i]}
	}
	rep.Overall.finish()
	rep.AsWhite.finish()
	rep.AsBlack.finish()
	if oppN > 0 {
		rep.AvgOppRating = oppSum / oppN
	}
	if accN > 0 {
		rep.Accuracy = fp(accTotal / float64(accN))
	}
	for _, ps := range rep.Phases {
		if ps.Moves > 0 {
			ps.Accuracy = fp(ps.accSum / float64(ps.Moves))
			ps.BlundersPer100 = round1(100 * float64(ps.Blunders) / float64(ps.Moves))
			ps.ErrorsPer100 = round1(100 * float64(ps.Mistakes+ps.Blunders) / float64(ps.Moves))
		}
	}
	c := &rep.Clock
	if c.MovesUnderPressure > 0 {
		c.ErrorRateUnderPressure = round3(float64(c.errPressure) / float64(c.MovesUnderPressure))
	}
	if n := c.MovesWithClock - c.MovesUnderPressure; n > 0 {
		c.ErrorRateNormal = round3(float64(c.errNormal) / float64(n))
	}
	cv := &rep.Conversion
	if cv.WinningGames > 0 {
		cv.Rate = fp(100 * float64(cv.Converted) / float64(cv.WinningGames))
	}
	if cv.LosingGames > 0 {
		cv.SaveRate = fp(100 * float64(cv.Saved) / float64(cv.LosingGames))
	}

	rep.OpeningsWhite = finishOpenings(openW)
	rep.OpeningsBlack = finishOpenings(openB)
	rep.Repertoire.FirstMoveAsWhite = shares(firstW)
	rep.Repertoire.RepliesAsBlack = map[string][]MoveShare{}
	for w1, m := range repliesB {
		rep.Repertoire.RepliesAsBlack[w1] = shares(m)
	}

	sort.Slice(outs, func(i, j int) bool { return outs[i].WinDrop > outs[j].WinDrop })
	if len(outs) > 40 {
		outs = outs[:40]
	}
	rep.Mistakes = outs
	if rep.Mistakes == nil {
		rep.Mistakes = []MistakeOut{}
	}
	trees.White.prune()
	trees.Black.prune()
	rep.Tree = trees
	rep.Priorities, rep.Avoid = priorities(rep)
	rep.Insights = insights(rep)
	return Result{Report: rep, Mistakes: mistakes}
}

func mistakeOut(in Input, g store.Game, m store.Move, white bool, before, after chessx.Eval, drop float64, j chessx.Judgement, bestUCI string, clockBefore, opp int) MistakeOut {
	fen := in.FENs[m.HashBefore]
	mo := MistakeOut{
		GameID: g.ID, GameURL: g.URL, Ply: m.Ply, Hash: fmt.Sprint(m.HashBefore), FEN: fen,
		Played: m.SAN, PlayedUCI: m.UCI, Judgement: string(j), WinDrop: round3(drop),
		Phase: m.Phase, Opening: g.Opening, OppRating: opp, PlayerColor: "black",
	}
	if white {
		mo.PlayerColor = "white"
	}
	num := (m.Ply + 1) / 2
	if m.WhiteMoved {
		mo.MoveNumber = fmt.Sprintf("%d.", num)
	} else {
		mo.MoveNumber = fmt.Sprintf("%d...", num)
	}
	sign := 1
	if !white {
		sign = -1
	}
	mo.EvalBefore = sign * before.WhiteCP()
	mo.EvalAfter = sign * after.WhiteCP()
	if bestUCI != "" && bestUCI != m.UCI && fen != "" {
		if pos, err := chessx.ParseFEN(fen); err == nil {
			if san, err := chessx.UCIToSAN(pos, bestUCI); err == nil {
				mo.Best, mo.BestUCI = san, bestUCI
			}
		}
	}
	if m.ClockCS != nil && clockBefore > 0 {
		s := clockBefore / 100
		mo.ClockSecs = &s
	}
	return mo
}

func finishOpenings(m map[string]*OpeningLine) []*OpeningLine {
	out := make([]*OpeningLine, 0, len(m))
	for _, ol := range m {
		ol.Record.finish()
		best, bestN := "", 0
		for n, c := range ol.names {
			if c > bestN || (c == bestN && n < best) {
				best, bestN = n, c
			}
		}
		ol.Name = best
		if ol.accN > 0 {
			ol.Accuracy = fp(ol.accSum / float64(ol.accN))
		}
		out = append(out, ol)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Record.Games != out[j].Record.Games {
			return out[i].Record.Games > out[j].Record.Games
		}
		return out[i].Family < out[j].Family
	})
	return out
}

func shares(m map[string]*Record) []MoveShare {
	total := 0
	for _, r := range m {
		total += r.Games
	}
	out := make([]MoveShare, 0, len(m))
	for mv, r := range m {
		r.finish()
		out = append(out, MoveShare{Move: mv, Games: r.Games, Share: round3(float64(r.Games) / float64(total)), Score: r.Score})
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Games != out[j].Games {
			return out[i].Games > out[j].Games
		}
		return out[i].Move < out[j].Move
	})
	return out
}

// priorities ranks lines to steer towards (he scores badly) and away from
// (he scores well). Value = how often he reaches the line x how badly he
// does there. Each entry carries a confidence from its Wilson interval, so
// three lucky losses are shown as "low" confidence, not as a sure thing.
func priorities(rep Report) (aim, avoid []Priority) {
	consider := func(lines []*OpeningLine, total int, youPlay string) {
		for _, ol := range lines {
			n := ol.Record.Games
			if n < 3 || total == 0 {
				continue
			}
			share := float64(n) / float64(total)
			p := Priority{YouPlay: youPlay, Line: ol.Family, Games: n, Share: round3(share),
				HisScore: ol.Record.Score, HisLow: ol.Record.ScoreLow, HisHigh: ol.Record.ScoreHigh}
			switch {
			case ol.Record.Score < 0.5:
				p.Value = round3(share * (1 - ol.Record.Score))
				p.Confidence = confidence(ol.Record.ScoreHigh < 0.5, ol.Record.ScoreHigh < 0.65)
				p.Reason = fmt.Sprintf("Opponent scores %.0f%% over %d games here.", 100*ol.Record.Score, n)
				aim = append(aim, p)
			case ol.Record.Score > 0.6:
				p.Value = round3(share * ol.Record.Score)
				p.Confidence = confidence(ol.Record.ScoreLow > 0.5, ol.Record.ScoreLow > 0.35)
				p.Reason = fmt.Sprintf("Opponent scores %.0f%% over %d games here.", 100*ol.Record.Score, n)
				avoid = append(avoid, p)
			}
		}
	}
	// When he has White, you have Black, and vice versa.
	consider(rep.OpeningsWhite, rep.AsWhite.Games, "black")
	consider(rep.OpeningsBlack, rep.AsBlack.Games, "white")
	rank := func(ps []Priority) {
		sort.Slice(ps, func(i, j int) bool {
			ci, cj := confRank[ps[i].Confidence], confRank[ps[j].Confidence]
			if ci != cj {
				return ci > cj
			}
			return ps[i].Value > ps[j].Value
		})
	}
	rank(aim)
	rank(avoid)
	if len(aim) > 6 {
		aim = aim[:6]
	}
	if len(avoid) > 4 {
		avoid = avoid[:4]
	}
	if aim == nil {
		aim = []Priority{}
	}
	if avoid == nil {
		avoid = []Priority{}
	}
	return aim, avoid
}

var confRank = map[string]int{"high": 3, "medium": 2, "low": 1}

func confidence(high, medium bool) string {
	switch {
	case high:
		return "high"
	case medium:
		return "medium"
	}
	return "low"
}

// phaseInsight compares the middlegame with the endgame. The opening is left
// out: many opening moves are memorised, so its low error rate says little
// about skill. A claim needs enough moves in both phases and a clear gap.
func phaseInsight(phases []*PhaseStats) string {
	var mid, end *PhaseStats
	for _, ps := range phases {
		switch ps.Phase {
		case string(chessx.PhaseMiddlegame):
			mid = ps
		case string(chessx.PhaseEndgame):
			end = ps
		}
	}
	if mid == nil || end == nil || mid.Moves < 150 || end.Moves < 150 {
		return ""
	}
	worse, better := mid, end
	if end.ErrorsPer100 > mid.ErrorsPer100 {
		worse, better = end, mid
	}
	if better.ErrorsPer100 <= 0 || worse.ErrorsPer100 < 1.5*better.ErrorsPer100 {
		return ""
	}
	return fmt.Sprintf("More errors in the %s: %.1f mistakes or blunders per 100 moves (%d moves), against %.1f in the %s (%d moves).",
		worse.Phase, worse.ErrorsPer100, worse.Moves, better.ErrorsPer100, better.Phase, better.Moves)
}

// insights writes plain-English findings, each backed by a number and only
// when the sample is large enough to mean something.
func insights(rep Report) []string {
	var out []string
	name := rep.Player.Username
	if len(rep.Priorities) > 0 {
		p := rep.Priorities[0]
		if p.Confidence != "low" {
			out = append(out, fmt.Sprintf("Best target: when you have %s, steer into the %s. %s", p.YouPlay, p.Line, p.Reason))
		}
	}
	if fm := rep.Repertoire.FirstMoveAsWhite; len(fm) > 0 && rep.AsWhite.Games >= 10 && fm[0].Share >= 0.8 {
		out = append(out, fmt.Sprintf("%s opens 1.%s in %.0f%% of White games: you can prepare one line deeply.", name, fm[0].Move, 100*fm[0].Share))
	}
	if s := phaseInsight(rep.Phases); s != "" {
		out = append(out, s)
	}
	c := rep.Clock
	// Moves within a game are not independent, so the claim also needs time
	// trouble in 10+ games, and the two 95% intervals must not overlap.
	normal := c.MovesWithClock - c.MovesUnderPressure
	if c.MovesUnderPressure >= 50 && c.GamesInTimeTrouble >= 10 && normal > 0 && c.ErrorRateUnderPressure >= 2*c.ErrorRateNormal {
		pLo, pHi := Wilson(c.ErrorRateUnderPressure, c.MovesUnderPressure)
		_, nHi := Wilson(c.ErrorRateNormal, normal)
		if pLo > nHi {
			out = append(out, fmt.Sprintf("Cracks under time pressure: %.0f%% (%.0f–%.0f%%) of their %d moves with little time left were mistakes or blunders, against %.0f%% of their other %d moves, over %d games with little time left. Keep the game complicated and the clock running.",
				100*c.ErrorRateUnderPressure, 100*pLo, 100*pHi, c.MovesUnderPressure, 100*c.ErrorRateNormal, normal, c.GamesInTimeTrouble))
		}
	}
	if rep.Overall.Games >= 20 && c.LossesOnTime*10 >= rep.Overall.Losses*3 && c.LossesOnTime >= 3 {
		out = append(out, fmt.Sprintf("%d of %d losses were on time.", c.LossesOnTime, rep.Overall.Losses))
	}
	cv := rep.Conversion
	// Conversion claims need the whole 95% interval on the unusual side:
	// players usually win most clearly winning games and save few lost ones.
	if cv.WinningGames >= 8 {
		p := float64(cv.Converted) / float64(cv.WinningGames)
		if lo, hi := Wilson(p, cv.WinningGames); hi < 0.75 {
			out = append(out, fmt.Sprintf("Struggles to convert: won only %d of %d games where they were clearly winning (%.0f–%.0f%%). Don't resign bad positions early.", cv.Converted, cv.WinningGames, 100*lo, 100*hi))
		}
	}
	if cv.LosingGames >= 8 {
		p := float64(cv.Saved) / float64(cv.LosingGames)
		if lo, hi := Wilson(p, cv.LosingGames); lo > 0.2 {
			out = append(out, fmt.Sprintf("Dangerous when worse: saved %d of %d clearly lost games (%.0f–%.0f%%). Do not relax when you are winning.", cv.Saved, cv.LosingGames, 100*lo, 100*hi))
		}
	}
	if len(rep.Avoid) > 0 && rep.Avoid[0].Confidence != "low" {
		a := rep.Avoid[0]
		out = append(out, fmt.Sprintf("Avoid the %s when you have %s. %s", a.Line, a.YouPlay, a.Reason))
	}
	if out == nil {
		out = []string{}
	}
	return out
}
