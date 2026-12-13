package api

import (
	"testing"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func TestBotETA(t *testing.T) {
	now := time.Date(2026, 12, 11, 12, 0, 0, 0, time.UTC)
	// Queued download of 2,000 games: 42 s of download plus training 54,000 moves (about 204 s).
	queued := botETA(store.BotJob{Kind: "bot.fetch", Status: "queued"}, "chesscom", 0, 2000, now)
	if queued < 235*time.Second || queued > 260*time.Second {
		t.Fatalf("queued fetch eta %v", queued)
	}
	// Lichess downloads are slower: 94 s for 2,000 games before training.
	if li := botETA(store.BotJob{Kind: "bot.fetch", Status: "queued"}, "lichess", 0, 2000, now); li < 285*time.Second || li > 310*time.Second {
		t.Fatalf("lichess queued eta %v", li)
	}
	// Training 53,192 moves, 60 s in: about 201 s in total, so about 141 s left.
	running := botETA(store.BotJob{Kind: "ml.bot", Status: "running", UpdatedAt: now.Add(-60 * time.Second)}, "chesscom", 53192, 2000, now)
	if running < 135*time.Second || running > 150*time.Second {
		t.Fatalf("running train eta %v", running)
	}
	// Past the estimate, it never says zero or less.
	late := botETA(store.BotJob{Kind: "ml.bot", Status: "running", UpdatedAt: now.Add(-time.Hour)}, "chesscom", 1000, 2000, now)
	if late != minRemainingStep {
		t.Fatalf("late eta %v", late)
	}
}
