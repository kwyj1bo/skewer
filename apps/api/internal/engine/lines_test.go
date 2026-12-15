package engine

import "testing"

func TestPartialMultiPVRetainsDisplacedRoot(t *testing.T) {
	previous := Line{Move: "e2e4", Depth: 8, PV: []string{"e2e4"}}
	current := Line{Move: "d2d4", Depth: 9, PV: []string{"d2d4"}}
	latest := map[int]Line{1: current, 2: {Move: "d2d4", Depth: 8}}
	byMove := map[string]Line{"e2e4": previous, "d2d4": current}
	lines := completeLines(latest, byMove, 2)
	if len(lines) != 2 || lines[0].Move != "d2d4" || lines[1].Move != "e2e4" || lines[1].Depth != 8 {
		t.Fatalf("partial iteration lost an already searched root: %+v", lines)
	}
	if len(completeLines(latest, byMove, 1)) != 1 {
		t.Fatal("retained roots exceeded requested MultiPV")
	}
}
