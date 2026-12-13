package chessx

import "math"

// Eval is an engine score from White's point of view.
// Exactly one of CP or Mate is meaningful: Mate != nil means forced mate in
// that many moves (positive = White mates).
type Eval struct {
	CP   int
	Mate *int
}

// mateCP is the centipawn value a forced mate is clamped to.
const mateCP = 1000

// WhiteCP returns the score in centipawns, clamping mates.
func (e Eval) WhiteCP() int {
	if e.Mate != nil {
		if *e.Mate > 0 {
			return mateCP
		}
		return -mateCP
	}
	if e.CP > mateCP {
		return mateCP
	}
	if e.CP < -mateCP {
		return -mateCP
	}
	return e.CP
}

// WinningChances maps an eval to [-1, 1] for White, using the logistic curve
// Lichess fits on real games: 2 / (1 + exp(-0.00368208 * cp)) - 1.
func WinningChances(e Eval) float64 {
	return 2/(1+math.Exp(-0.00368208*float64(e.WhiteCP()))) - 1
}

// MoverDrop is how much the mover's winning chances fell from before to
// after their move. Positive = the move made things worse for the mover.
func MoverDrop(before, after Eval, moverIsWhite bool) float64 {
	d := WinningChances(before) - WinningChances(after)
	if !moverIsWhite {
		d = -d
	}
	return d
}

// Judgement labels a move by the drop in the mover's winning chances, with the
// same thresholds Lichess uses (on the [-1, 1] scale).
type Judgement string

const (
	JudgementNone       Judgement = ""
	JudgementInaccuracy Judgement = "inaccuracy"
	JudgementMistake    Judgement = "mistake"
	JudgementBlunder    Judgement = "blunder"
)

func Judge(drop float64) Judgement {
	switch {
	case drop >= 0.3:
		return JudgementBlunder
	case drop >= 0.2:
		return JudgementMistake
	case drop >= 0.1:
		return JudgementInaccuracy
	default:
		return JudgementNone
	}
}

// MoveAccuracy turns a win-percentage drop into a 0-100 accuracy score with
// the formula Lichess publishes for its accuracy metric.
func MoveAccuracy(before, after Eval, moverIsWhite bool) float64 {
	winPct := func(e Eval) float64 {
		wc := WinningChances(e)
		if !moverIsWhite {
			wc = -wc
		}
		return 50 + 50*wc
	}
	diff := winPct(before) - winPct(after)
	if diff < 0 {
		diff = 0
	}
	acc := 103.1668*math.Exp(-0.04354*diff) - 3.1669
	return math.Max(0, math.Min(100, acc))
}
