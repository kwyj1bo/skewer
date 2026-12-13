package sources

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestFullHistoryTraversesArchivesAndResumes(t *testing.T) {
	var server *httptest.Server
	months := []string{}
	server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/pub/player/bob/games/archives" {
			fmt.Fprintf(w, `{"archives":[%q,%q]}`, server.URL+"/2026/01", server.URL+"/2026/02")
			return
		}
		months = append(months, r.URL.Path)
		json.NewEncoder(w).Encode(map[string]any{"games": []chessComGame{{UUID: r.URL.Path, Rules: "chess", PGN: samplePGN, TimeClass: "blitz"}}})
	}))
	defer server.Close()
	c := NewChessCom(server.URL, "test")
	cursor := ""
	count := 0
	opt := FetchOptions{AllHistory: true, Max: 1, Checkpoint: func(s string) error { cursor = s; return nil }}
	if err := c.FetchGames(context.Background(), "bob", opt, func(Game) error { count++; return nil }); err != nil {
		t.Fatal(err)
	}
	if count != 2 || cursor != server.URL+"/2026/01" {
		t.Fatalf("count=%d cursor=%s", count, cursor)
	}
	months = nil
	opt.Cursor = server.URL + "/2026/02"
	if err := c.FetchGames(context.Background(), "bob", opt, func(Game) error { return nil }); err != nil {
		t.Fatal(err)
	}
	if len(months) != 1 || months[0] != "/2026/01" {
		t.Fatalf("resumed archives: %v", months)
	}
}

func TestLichessFullHistoryOmitsMaxAndPropagatesPersistenceFailure(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Has("max") || r.URL.Query().Has("since") {
			t.Errorf("limited full history: %s", r.URL.RawQuery)
		}
		if r.URL.Query().Get("until") != "123" {
			t.Errorf("missing resume cursor")
		}
		fmt.Fprintln(w, `{"id":"one","createdAt":122,"speed":"rapid","status":"mate","moves":"e4 e5"}`)
	}))
	defer server.Close()
	failure := errors.New("persist failed")
	checkpoint := false
	l := NewLichess(server.URL, "test", "")
	err := l.FetchGames(context.Background(), "bob", FetchOptions{AllHistory: true, Max: 1, Cursor: "123", Checkpoint: func(string) error { checkpoint = true; return nil }}, func(Game) error { return failure })
	if !errors.Is(err, failure) || checkpoint {
		t.Fatalf("err=%v checkpoint=%t", err, checkpoint)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := l.FetchGames(ctx, "bob", FetchOptions{AllHistory: true}, func(Game) error { return nil }); err == nil {
		t.Fatal("cancellation ignored")
	}
}

func TestLichessHistoryIncludesUltraBulletInNormalizedScopes(t *testing.T) {
	for _, tc := range []string{"all", "", "bullet"} {
		t.Run("scope="+tc, func(t *testing.T) {
			emitted := 0
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				want := "ultraBullet,bullet,blitz,rapid,classical,correspondence"
				if tc == "bullet" {
					want = "ultraBullet,bullet"
				}
				if got := r.URL.Query().Get("perfType"); got != want {
					t.Errorf("perfType=%q, want %q", got, want)
				}
				fmt.Fprintln(w, `{"id":"ultra","speed":"ultraBullet","variant":"standard","status":"mate","moves":"e4 e5"}`)
			}))
			defer server.Close()
			l := NewLichess(server.URL, "test", "")
			if err := l.FetchGames(context.Background(), "target", FetchOptions{AllHistory: true, TimeClass: tc}, func(g Game) error {
				emitted++
				if g.TimeClass != TimeBullet {
					t.Errorf("ultraBullet normalized to %q", g.TimeClass)
				}
				return nil
			}); err != nil {
				t.Fatal(err)
			}
			if emitted != 1 {
				t.Fatalf("emitted %d games, want 1", emitted)
			}
		})
	}
}
