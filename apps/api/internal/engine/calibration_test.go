package engine

import (
	"context"
	"reflect"
	"strings"
	"testing"
)

func TestFixedNodeSearchDoesNotDependOnPreviousOpponent(t *testing.T) {
	p := newTestPool(t, 1)
	limits := Limits{Nodes: 12000, MoveTimeMS: 3000, MultiPV: 3}
	first, err := p.Analyse(context.Background(), startingFEN, limits)
	if err != nil {
		t.Fatal(err)
	}
	_, err = p.Analyse(context.Background(), blackMateFEN, Limits{Depth: 8, MultiPV: 3})
	if err != nil {
		t.Fatal(err)
	}
	second, err := p.Analyse(context.Background(), startingFEN, limits)
	if err != nil || !reflect.DeepEqual(first, second) {
		t.Fatalf("node results depend on previous work: %+v vs %+v (%v)", first, second, err)
	}
}

type canceledSearchInput struct {
	lines  chan string
	cancel context.CancelFunc
}

func (w canceledSearchInput) Write(p []byte) (int, error) {
	command := string(p)
	if strings.HasPrefix(command, "go ") {
		w.cancel()
	}
	if command == "stop\n" {
		w.lines <- "info depth 2 multipv 1 score cp 25 nodes 100 pv e2e4"
		w.lines <- "bestmove e2e4"
	}
	return len(p), nil
}
func (w canceledSearchInput) Close() error { return nil }

func TestFixedNodeSearchRejectsWatchdogPartialResult(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	lines := make(chan string, 4)
	lines <- "readyok"
	process := &process{stdin: canceledSearchInput{lines, cancel}, lines: lines, hashMB: 16}
	result, err := process.analyse(ctx, startingFEN, Limits{Nodes: 60000, MoveTimeMS: 3000, MultiPV: 1})
	if err == nil || len(result) != 0 {
		t.Fatalf("watchdog partial search accepted: %+v %v", result, err)
	}
}
