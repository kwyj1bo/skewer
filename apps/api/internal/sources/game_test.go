package sources

import (
	"reflect"
	"strings"
	"testing"
)

func TestClocksFromPGNStayAligned(t *testing.T) {
	cases := []struct {
		name     string
		movetext string
		want     []int
	}{
		{"missing clocks", "1. e4 e5 {[%clk 0:03:00]} 2. Nf3 Nc6 {[%clk 0:02:50]} 3. Bb5 *", []int{-1, 18000, -1, 17000, -1}},
		{"variation clocks", "1. e4 {[%clk 0:03:00]} (1. d4 {[%clk 0:01:00]} (1. c4 {[%clk 0:00:30]})) e5 {[%clk 0:02:59]} 2. Nf3 *", []int{18000, 17900, -1}},
		{"clock before first move", "{[%clk 0:05:00]} 1.e4 e5 {[%clk 0:02:59]} *", []int{-1, 17900}},
		{"multiple comments on one ply", "1.e4 {text (with parentheses)} {[%clk 0:03:00]} 1...e5 1-0", []int{18000, -1}},
		{"no clocks", "1. e4 e5 2. Nf3 *", []int{-1, -1, -1}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := ClocksFromPGN(tc.movetext); !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("clocks: got %v, want %v", got, tc.want)
			}
			pgn := "[Result \"*\"]\n\n" + tc.movetext
			upload := ParseUploadedPGN(pgn)
			if len(upload) != 1 || !reflect.DeepEqual(upload[0].ClocksCS, tc.want) {
				t.Fatalf("uploaded clocks: %+v", upload)
			}
			chesscom, ok := (chessComGame{Rules: "chess", PGN: pgn}).toGame()
			if !ok || !reflect.DeepEqual(chesscom.ClocksCS, tc.want) {
				t.Fatalf("Chess.com clocks: %v (ok=%v)", chesscom.ClocksCS, ok)
			}
		})
	}
}

func TestTournamentTimeControls(t *testing.T) {
	cases := []struct {
		control string
		class   string
		base    int
	}{
		{"40/7200:3600", TimeClassical, 7200},
		{"40/5400+30:1800+30", TimeClassical, 5400},
		{"40/120+2:3600", TimeBlitz, 120},
		{"40/300+5:1800", TimeRapid, 300},
		{"40/60:3600", TimeBullet, 60},
		{"7200:3600", TimeClassical, 7200},
		{"1/86400", TimeCorrespondence, 0},
		{"?", "", 0},
		{"-", TimeCorrespondence, 0},
		{"", TimeCorrespondence, 0},
	}
	for _, tc := range cases {
		t.Run(tc.control, func(t *testing.T) {
			if got := TimeClassFromControl(tc.control); got != tc.class {
				t.Errorf("class: got %q, want %q", got, tc.class)
			}
			if got := BaseSeconds(tc.control); got != tc.base {
				t.Errorf("base: got %d, want %d", got, tc.base)
			}
		})
	}
}

func TestSplitPGNLineEndings(t *testing.T) {
	want := SplitPGN(samplePGN + samplePGN)
	for _, data := range []string{
		strings.ReplaceAll(samplePGN+samplePGN, "\n", "\r\n"),
		strings.TrimRight(samplePGN+samplePGN, "\n"),
	} {
		if got := SplitPGN(data); !reflect.DeepEqual(got, want) {
			t.Fatalf("split games: got %+v, want %+v", got, want)
		}
	}
}
