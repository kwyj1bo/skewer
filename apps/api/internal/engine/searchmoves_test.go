package engine

import (
	"bytes"
	"context"
	"reflect"
	"strings"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
)

const startingFEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
const blackMateFEN = "rnb1k1nr/pppp1ppp/8/2b1p3/4P2q/2N2N2/PPPP1PPP/R1BQKB1R b KQkq - 4 4"

type commandBuffer struct{ bytes.Buffer }

func (b *commandBuffer) Close() error { return nil }

func TestRestrictedSearchCommand(t *testing.T) {
	commands := &commandBuffer{}
	p := &process{stdin: commands, lines: make(chan string, 2)}
	p.lines <- "info depth 6 multipv 1 score cp 35 pv e7e5 g1f3"
	p.lines <- "bestmove e7e5"
	fen := "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
	moves := []string{"e7e5", "c7c5", "e7e5"}
	lines, err := p.analyse(context.Background(), fen, Limits{Depth: 6, MoveTimeMS: 100, MultiPV: 8, SearchMoves: moves})
	if err != nil {
		t.Fatal(err)
	}
	want := "setoption name MultiPV value 2\nposition fen " + fen + "\ngo depth 6 movetime 100 searchmoves c7c5 e7e5\n"
	if commands.String() != want {
		t.Fatalf("unexpected UCI commands:\n%s", commands.String())
	}
	if len(lines) != 1 || lines[0].CP != -35 || lines[0].Eval.CP != -35 {
		t.Fatalf("Black's centipawn score must be stored from White's view: %+v", lines)
	}
	if !reflect.DeepEqual(moves, []string{"e7e5", "c7c5", "e7e5"}) {
		t.Fatal("validation must not mutate the caller's root list")
	}
}

func TestEngineRejectsInvalidRootBeforeSendingCommands(t *testing.T) {
	for _, moves := range [][]string{
		{"e2e5"}, {"e7e5"}, {"0000"}, {""}, {"e2e4\nquit"}, {"e2e4 searchmoves d2d4"},
		{"e2e4 "}, {"E2E4"}, {"e2e4q"}, {"e2e4", "bad"},
		{"e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4", "e2e4"},
	} {
		t.Run(strings.Join(moves, ","), func(t *testing.T) {
			commands := &commandBuffer{}
			p := &process{stdin: commands}
			if _, err := p.analyse(context.Background(), startingFEN, Limits{SearchMoves: moves}); err == nil {
				t.Fatal("invalid root moves must fail")
			}
			if commands.Len() != 0 {
				t.Fatalf("invalid root sent UCI commands: %q", commands.String())
			}
		})
	}
}

func TestValidateSpecialRootMoves(t *testing.T) {
	for _, tc := range []struct {
		name  string
		fen   string
		moves []string
	}{
		{"promotion", "4k3/P7/8/8/8/8/8/4K3 w - - 0 1", []string{"a7a8n", "a7a8q"}},
		{"castling", "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", []string{"e1c1", "e1g1"}},
		{"en passant", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", []string{"e5d6"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			pos, err := chessx.ParseFEN(tc.fen)
			if err != nil {
				t.Fatal(err)
			}
			got, err := ValidateSearchMoves(pos, tc.moves)
			if err != nil || !reflect.DeepEqual(got, tc.moves) {
				t.Fatalf("valid special root moves rejected: %v, %v", got, err)
			}
		})
	}
}

func TestStockfishRestrictedRootsAndReset(t *testing.T) {
	p := newTestPool(t, 1)
	for _, move := range []string{"h4h5", "h4f2"} {
		lines, err := p.Analyse(context.Background(), blackMateFEN, Limits{Depth: 6, MultiPV: 8, SearchMoves: []string{move}})
		if err != nil || len(lines) != 1 || lines[0].Move != move {
			t.Fatalf("want only root %s, got %+v, %v", move, lines, err)
		}
		if move == "h4f2" && (lines[0].Mate == nil || *lines[0].Mate != -1 || lines[0].CP != -1000) {
			t.Fatalf("want Black's mate from White's view: %+v", lines)
		}
	}
	moves := []string{"a2a3", "a2a4", "b2b3", "b2b4", "c2c3", "c2c4", "d2d3", "d2d4"}
	lines, err := p.Analyse(context.Background(), startingFEN, Limits{Depth: 4, MultiPV: 8, SearchMoves: moves})
	if err != nil || len(lines) != 8 {
		t.Fatalf("want eight restricted lines, got %+v, %v", lines, err)
	}
	seen := map[string]bool{}
	for _, line := range lines {
		seen[line.Move] = true
	}
	for _, move := range moves {
		if !seen[move] {
			t.Fatalf("missing restricted root %s: %+v", move, lines)
		}
	}
	lines, err = p.Analyse(context.Background(), blackMateFEN, Limits{Depth: 6})
	if err != nil || len(lines) != 1 || lines[0].Move != "h4f2" {
		t.Fatalf("unrestricted search after restricted searches: %+v, %v", lines, err)
	}
}
