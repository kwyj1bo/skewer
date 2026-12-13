package report

import (
	"math"
	"sort"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

const (
	// TreePlies is how deep the opening tree goes (8 moves each).
	TreePlies = 16
	// TreeMinGames drops lines seen in fewer games: a single game is an
	// anecdote, not a repertoire.
	TreeMinGames = 2
)

// Trees holds the player's opening tree as White and as Black.
type Trees struct {
	White *TreeNode `json:"white"`
	Black *TreeNode `json:"black"`
}

// TreeNode is a position reached by a sequence of moves from the start. The
// counts are games that reached it, scored from the player's point of view.
type TreeNode struct {
	SAN    string `json:"san,omitempty"` // the move that led here (empty at the root)
	UCI    string `json:"uci,omitempty"`
	Games  int    `json:"n"`
	Wins   int    `json:"w"`
	Draws  int    `json:"d"`
	Losses int    `json:"l"`
	// Expected is the sum, over games with both ratings known (Rated), of the
	// score the rating difference predicts (Elo formula). Comparing the real
	// score with it separates "weak in this line" from "met stronger players
	// in this line".
	Expected float64 `json:"e"`
	Rated    int     `json:"r"`
	// RatedPoints is the player's real score over the same Rated games, so
	// the comparison with Expected uses one population.
	RatedPoints float64     `json:"rp"`
	Last        *time.Time  `json:"last,omitempty"`  // newest game that reached it
	First       *time.Time  `json:"first,omitempty"` // oldest game that reached it
	Children    []*TreeNode `json:"c,omitempty"`
	GameIDs     []int64     `json:"g,omitempty"` // up to 5 newest games, for "show me a game"
	index       map[string]*TreeNode
}

func newTreeNode() *TreeNode { return &TreeNode{index: map[string]*TreeNode{}} }

func (t *TreeNode) count(pts float64, g store.Game, exp float64) {
	t.Games++
	if exp >= 0 {
		t.Expected += exp
		t.Rated++
		t.RatedPoints += pts
	}
	switch pts {
	case 1:
		t.Wins++
	case 0.5:
		t.Draws++
	default:
		t.Losses++
	}
	if t.Last == nil || g.PlayedAt.After(*t.Last) {
		at := g.PlayedAt
		t.Last = &at
	}
	if t.First == nil || g.PlayedAt.Before(*t.First) {
		at := g.PlayedAt
		t.First = &at
	}
	if len(t.GameIDs) < 5 {
		t.GameIDs = append(t.GameIDs, g.ID)
	}
}

// add walks one game into the tree. Games arrive newest first, so the game
// ids kept on each node are the newest ones.
//
// exp is the player's expected score from the ratings, or -1 when unknown.
func (t *TreeNode) add(g store.Game, pts, exp float64) {
	node := t
	node.count(pts, g, exp)
	for i, m := range g.Moves {
		if i >= TreePlies {
			break
		}
		child, ok := node.index[m.UCI]
		if !ok {
			child = newTreeNode()
			child.SAN, child.UCI = m.SAN, m.UCI
			node.index[m.UCI] = child
			node.Children = append(node.Children, child)
		}
		child.count(pts, g, exp)
		node = child
	}
}

// ExpectedScore is the Elo expectation for a player rated mine against opp.
func ExpectedScore(mine, opp int) float64 {
	return 1 / (1 + math.Pow(10, float64(opp-mine)/400))
}

// prune drops rare lines and sorts children by games (then by move).
func (t *TreeNode) prune() {
	t.Expected = math.Round(t.Expected*1000) / 1000
	kept := t.Children[:0]
	for _, c := range t.Children {
		if c.Games >= TreeMinGames {
			c.prune()
			kept = append(kept, c)
		}
	}
	t.Children = kept
	if len(t.Children) == 0 {
		t.Children = nil
	}
	sort.Slice(t.Children, func(i, j int) bool {
		if t.Children[i].Games != t.Children[j].Games {
			return t.Children[i].Games > t.Children[j].Games
		}
		return t.Children[i].SAN < t.Children[j].SAN
	})
	t.index = nil
}
