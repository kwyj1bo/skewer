package sources

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

const samplePGN = `[Event "Live Chess"]
[Site "Chess.com"]
[Date "2026.11.30"]
[White "alice"]
[Black "bob"]
[Result "0-1"]
[WhiteElo "1500"]
[BlackElo "1520"]
[TimeControl "180+2"]
[Termination "bob won by checkmate"]

1. e4 {[%clk 0:03:01.1]} 1... e5 {[%clk 0:03:00.5]} 2. Bc4 {[%clk 0:03:01.9]} 2... Nc6 {[%clk 0:02:59.2]}
3. Qh5 {[%clk 0:03:02]} 3... Nf6?? {[%clk 0:02:58]} (3... g6) 4. Qxf7# {[%clk 0:03:01]} 1-0
`

func TestMovetextSANsAndClocks(t *testing.T) {
	pg := SplitPGN(samplePGN)
	if len(pg) != 1 {
		t.Fatalf("want 1 game, got %d", len(pg))
	}
	sans := MovetextSANs(pg[0].Movetext)
	want := "e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#"
	if got := strings.Join(sans, " "); got != want {
		t.Fatalf("sans:\n got %q\nwant %q", got, want)
	}
	clocks := ClocksFromPGN(pg[0].Movetext)
	if len(clocks) != 7 || clocks[0] != 18110 || clocks[4] != 18200 {
		t.Fatalf("clocks wrong: %v", clocks)
	}
}

func TestUploadedPGNIsIdempotent(t *testing.T) {
	a := ParseUploadedPGN(samplePGN)
	b := ParseUploadedPGN(samplePGN)
	if len(a) != 1 || a[0].ExternalID != b[0].ExternalID {
		t.Fatal("same PGN must give the same game id")
	}
	if a[0].TimeClass != TimeBlitz || a[0].White.Rating != 1500 {
		t.Fatalf("unexpected game: %+v", a[0])
	}
}

func TestTimeClassFromControl(t *testing.T) {
	cases := map[string]string{"60+0": "bullet", "180+2": "blitz", "600+0": "rapid", "1800+20": "classical", "1/86400": "correspondence"}
	for tc, want := range cases {
		if got := TimeClassFromControl(tc); got != want {
			t.Errorf("%s: got %s want %s", tc, got, want)
		}
	}
}

func TestLichessFetchParsesNDJSON(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasPrefix(r.URL.Path, "/api/games/user/someone") {
			t.Errorf("unexpected path %s", r.URL.Path)
		}
		if r.URL.Query().Get("perfType") != "blitz" || r.URL.Query().Get("evals") != "true" {
			t.Errorf("missing query params: %s", r.URL.RawQuery)
		}
		fmt.Fprintln(w, `{"id":"abc12345","rated":true,"variant":"standard","speed":"blitz","status":"mate","lastMoveAt":1765000000000,"winner":"white","moves":"e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#","clocks":[18003,18003,17800,17900,17500,17700,17400],"clock":{"initial":180,"increment":2},"players":{"white":{"user":{"name":"Someone"},"rating":1610},"black":{"user":{"name":"Other"},"rating":1590}},"analysis":[{"eval":30},{"eval":25},{"eval":-20},{"eval":-10},{"eval":-30},{"mate":1},{"mate":0}]}`)
		fmt.Fprintln(w, `{"id":"var00001","variant":"chess960","status":"mate","moves":"e4"}`)
	}))
	defer srv.Close()
	l := NewLichess(srv.URL, "test", "")
	var games []Game
	err := l.FetchGames(context.Background(), "someone", FetchOptions{TimeClass: "blitz", Max: 10}, func(g Game) error {
		games = append(games, g)
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(games) != 1 {
		t.Fatalf("variant games must be skipped, got %d", len(games))
	}
	g := games[0]
	if g.Result != "1-0" || g.TimeControl != "180+2" || len(g.SAN) != 7 || g.ClocksCS[2] != 17800 {
		t.Fatalf("bad game: %+v", g)
	}
	if g.SourceEvals[5] == nil || g.SourceEvals[5].Mate == nil {
		t.Fatal("mate eval should be parsed")
	}
}

func TestChessComFetchNewestFirstWithSince(t *testing.T) {
	var srv *httptest.Server
	srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/pub/player/bob/games/archives":
			fmt.Fprintf(w, `{"archives":["%[1]s/pub/player/bob/games/2026/10","%[1]s/pub/player/bob/games/2026/11"]}`, srv.URL)
		case "/pub/player/bob/games/2026/11":
			pgn := strings.ReplaceAll(samplePGN, "\n", "\\n")
			pgn = strings.ReplaceAll(pgn, `"`, `\"`)
			fmt.Fprintf(w, `{"games":[{"url":"https://www.chess.com/game/live/1","uuid":"u1","pgn":"%s","time_control":"180+2","end_time":1795936000,"rated":true,"time_class":"blitz","rules":"chess","white":{"username":"alice","rating":1500},"black":{"username":"bob","rating":1520}},{"url":"https://www.chess.com/game/live/2","uuid":"u2","pgn":"%s","time_control":"180+2","end_time":1796036000,"rated":true,"time_class":"blitz","rules":"chess","white":{"username":"alice","rating":1500},"black":{"username":"bob","rating":1520}}]}`, pgn, pgn)
		case "/pub/player/bob/games/2026/10":
			t.Error("October archive is older than Since and must not be fetched")
			fmt.Fprint(w, `{"games":[]}`)
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()
	c := NewChessCom(srv.URL, "test")
	var ids []string
	since := time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC)
	err := c.FetchGames(context.Background(), "Bob", FetchOptions{TimeClass: "all", Max: 10, Since: since}, func(g Game) error {
		ids = append(ids, g.ExternalID)
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(ids, ",") != "u2,u1" {
		t.Fatalf("want newest first u2,u1, got %v", ids)
	}
}
