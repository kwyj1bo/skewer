package chessx

import (
	"math"
	"testing"

	"github.com/notnil/chess"
)

func TestHashTranspositionsMatch(t *testing.T) {
	a, err := ReplaySAN([]string{"Nf3", "Nf6", "Nc3", "Nc6"})
	if err != nil {
		t.Fatal(err)
	}
	b, err := ReplaySAN([]string{"Nc3", "Nc6", "Nf3", "Nf6"})
	if err != nil {
		t.Fatal(err)
	}
	if a[3].HashAfter != b[3].HashAfter {
		t.Fatalf("transposed positions should hash equal: %d vs %d", a[3].HashAfter, b[3].HashAfter)
	}
	if a[0].HashAfter == a[1].HashAfter {
		t.Fatal("different positions should not collide")
	}
}

func TestHashIgnoresUncapturableEnPassant(t *testing.T) {
	// After 1.e4 FEN has an en passant square e3, but no black pawn can take.
	withEP, _ := ParseFEN("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1")
	noEP, _ := ParseFEN("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
	if Hash(withEP) != Hash(noEP) {
		t.Fatal("uncapturable en passant square must not change the hash")
	}
	// Here a black pawn on d4 can take on e3, so the hash must differ.
	capt, _ := ParseFEN("rnbqkbnr/ppp1pppp/8/8/3pP3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 3")
	nocapt, _ := ParseFEN("rnbqkbnr/ppp1pppp/8/8/3pP3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 3")
	if Hash(capt) == Hash(nocapt) {
		t.Fatal("capturable en passant square must change the hash")
	}
}

func TestHashStableAcrossRuns(t *testing.T) {
	// Pinned value: if this changes, every stored position hash is invalid.
	got := Hash(chess.StartingPosition())
	const want = uint64(17392051958119579066)
	if got != want {
		t.Fatalf("start position hash changed: %d", got)
	}
	if got == 0 {
		t.Fatal("hash should not be zero")
	}
}

func TestWinningChances(t *testing.T) {
	if wc := WinningChances(Eval{CP: 0}); math.Abs(wc) > 1e-9 {
		t.Fatalf("equal position should be 0, got %f", wc)
	}
	m := 3
	if wc := WinningChances(Eval{Mate: &m}); wc < 0.9 {
		t.Fatalf("mate for white should be near 1, got %f", wc)
	}
	// Dropping from +300 to -300 as White is a blunder.
	if j := Judge(MoverDrop(Eval{CP: 300}, Eval{CP: -300}, true)); j != JudgementBlunder {
		t.Fatalf("want blunder, got %q", j)
	}
	// The same swing is a gain for Black.
	if d := MoverDrop(Eval{CP: 300}, Eval{CP: -300}, false); d >= 0 {
		t.Fatalf("black improved, drop should be negative, got %f", d)
	}
	if j := Judge(MoverDrop(Eval{CP: 20}, Eval{CP: 0}, true)); j != JudgementNone {
		t.Fatalf("tiny drop should be no judgement, got %q", j)
	}
}

func TestMoveAccuracy(t *testing.T) {
	if a := MoveAccuracy(Eval{CP: 50}, Eval{CP: 50}, true); a < 99 {
		t.Fatalf("no loss should be ~100, got %f", a)
	}
	if a := MoveAccuracy(Eval{CP: 300}, Eval{CP: -500}, true); a > 30 {
		t.Fatalf("big loss should be low accuracy, got %f", a)
	}
}

func TestPhases(t *testing.T) {
	start := chess.StartingPosition()
	if p := PhaseOf(start, 1); p != PhaseOpening {
		t.Fatalf("start is opening, got %s", p)
	}
	kr, _ := ParseFEN("8/5k2/8/8/8/8/2K5/3R4 w - - 0 50")
	if p := PhaseOf(kr, 99); p != PhaseEndgame {
		t.Fatalf("K+R vs K is endgame, got %s", p)
	}
	if p := PhaseOf(start, 30); p != PhaseMiddlegame {
		t.Fatalf("full material after ply 20 is middlegame, got %s", p)
	}
}

func TestClassifyOpening(t *testing.T) {
	plies, err := ReplaySAN([]string{"e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6"})
	if err != nil {
		t.Fatal(err)
	}
	o := ClassifyOpening(plies)
	if o.ECO != "B90" || OpeningFamily(o.Name) != "Sicilian Defense" {
		t.Fatalf("want Najdorf B90, got %+v", o)
	}
	// Transposition: reach the Najdorf by a different move order.
	plies2, err := ReplaySAN([]string{"Nf3", "c5", "e4", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6"})
	if err != nil {
		t.Fatal(err)
	}
	if o2 := ClassifyOpening(plies2); o2.ECO != "B90" {
		t.Fatalf("transposition should still be B90, got %+v", o2)
	}
}

func TestReplayUCIAndSAN(t *testing.T) {
	plies, err := ReplayUCI(nil, []string{"e2e4", "e7e5", "g1f3"})
	if err != nil {
		t.Fatal(err)
	}
	if plies[2].SAN != "Nf3" || !plies[2].WhiteMoved || plies[1].WhiteMoved {
		t.Fatalf("unexpected replay: %+v", plies[2])
	}
	if _, err := ReplayUCI(nil, []string{"e2e5"}); err == nil {
		t.Fatal("illegal move should fail")
	}
}
