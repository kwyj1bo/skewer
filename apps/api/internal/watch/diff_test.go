package watch

import (
	"strings"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/report"
)

func rep(first string, share float64, family string, score float64) report.Report {
	return report.Report{
		Repertoire:    report.Repertoire{FirstMoveAsWhite: []report.MoveShare{{Move: first, Games: 30, Share: share}}},
		OpeningsWhite: []*report.OpeningLine{{Family: family, Record: report.Record{Games: 20}}},
		Overall:       report.Record{Games: 100, Score: score},
	}
}

func TestDiff(t *testing.T) {
	old := rep("e4", 0.8, "Ruy Lopez", 0.60)
	if got := Diff(old, rep("d4", 0.6, "Queen's Gambit", 0.45), 2); got != nil {
		t.Fatalf("too few new games should give no changes, got %v", got)
	}
	if got := Diff(old, rep("e4", 0.75, "Ruy Lopez", 0.62), 10); len(got) != 1 || got[0].Kind != "games" {
		t.Fatalf("small shifts are noise, got %v", got)
	}
	got := Diff(old, rep("d4", 0.6, "Queen's Gambit", 0.45), 25)
	var all []string
	for _, c := range got {
		all = append(all, c.Text)
	}
	text := strings.Join(all, " | ")
	for _, want := range []string{"25 new games", "from e4 to d4", "now Queen's Gambit (was Ruy Lopez)", "Score down from 60% to 45%"} {
		if !strings.Contains(text, want) {
			t.Errorf("missing %q in %q", want, text)
		}
	}
	if got := Diff(old, rep("e4", 0.55, "Ruy Lopez", 0.6), 25); len(got) != 2 || !strings.Contains(got[1].Text, "fell from 80% to 55%") {
		t.Errorf("share shift: %v", got)
	}
}
