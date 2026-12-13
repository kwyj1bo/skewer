// Package watch implements the watchlist: a daily scheduler re-scouts
// followed players, and a diff job tells each follower what changed.
package watch

import (
	"fmt"
	"math"

	"github.com/kwyj1bo/skewer/apps/api/internal/report"
)

// Change is one thing that is different between two reports of a player.
type Change struct {
	Kind string `json:"kind"`
	Text string `json:"text"`
}

// Thresholds below which a difference is noise for the sample sizes Skewer
// works with (100 games): a 10-point score swing over ~20 new games is about
// one standard error.
const (
	shareShift  = 0.15
	scoreShift  = 0.10
	accShift    = 3.0
	minNewGames = 3
)

// Diff compares the previous report with the new one. newGames is the number
// of games played since the previous report's last game.
func Diff(old, cur report.Report, newGames int) []Change {
	var out []Change
	if newGames < minNewGames {
		return nil
	}
	out = append(out, Change{"games", fmt.Sprintf("%d new games since the last report.", newGames)})

	if c, ok := topChange("first move as White", old.Repertoire.FirstMoveAsWhite, cur.Repertoire.FirstMoveAsWhite); ok {
		out = append(out, c)
	}
	for _, first := range []string{"e4", "d4", "c4", "Nf3"} {
		if c, ok := topChange("reply to 1."+first, old.Repertoire.RepliesAsBlack[first], cur.Repertoire.RepliesAsBlack[first]); ok {
			out = append(out, c)
		}
	}
	if c, ok := familyChange("White", old.OpeningsWhite, cur.OpeningsWhite); ok {
		out = append(out, c)
	}
	if c, ok := familyChange("Black", old.OpeningsBlack, cur.OpeningsBlack); ok {
		out = append(out, c)
	}
	if old.Overall.Games > 0 && cur.Overall.Games > 0 {
		if d := cur.Overall.Score - old.Overall.Score; math.Abs(d) >= scoreShift {
			out = append(out, Change{"form", fmt.Sprintf("Score %s from %.0f%% to %.0f%%.", upDown(d), old.Overall.Score*100, cur.Overall.Score*100)})
		}
	}
	if old.Accuracy != nil && cur.Accuracy != nil {
		if d := *cur.Accuracy - *old.Accuracy; math.Abs(d) >= accShift {
			out = append(out, Change{"accuracy", fmt.Sprintf("Accuracy %s from %.1f to %.1f.", upDown(d), *old.Accuracy, *cur.Accuracy)})
		}
	}
	return out
}

func topChange(what string, old, cur []report.MoveShare) (Change, bool) {
	if len(old) == 0 || len(cur) == 0 || cur[0].Games < minNewGames {
		return Change{}, false
	}
	if old[0].Move != cur[0].Move {
		return Change{"repertoire", fmt.Sprintf("Main %s changed from %s to %s (%.0f%% of games now).", what, old[0].Move, cur[0].Move, cur[0].Share*100)}, true
	}
	if d := cur[0].Share - old[0].Share; math.Abs(d) >= shareShift {
		return Change{"repertoire", fmt.Sprintf("%s %s from %.0f%% to %.0f%% as their %s.", cur[0].Move, playsMoreLess(d), old[0].Share*100, cur[0].Share*100, what)}, true
	}
	return Change{}, false
}

func familyChange(colour string, old, cur []*report.OpeningLine) (Change, bool) {
	if len(old) == 0 || len(cur) == 0 || old[0].Family == cur[0].Family || cur[0].Record.Games < minNewGames {
		return Change{}, false
	}
	return Change{"opening", fmt.Sprintf("Most played opening as %s is now %s (was %s).", colour, cur[0].Family, old[0].Family)}, true
}

func upDown(d float64) string {
	if d > 0 {
		return "up"
	}
	return "down"
}

func playsMoreLess(d float64) string {
	if d > 0 {
		return "rose"
	}
	return "fell"
}
