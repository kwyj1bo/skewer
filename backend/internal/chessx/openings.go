package chessx

import (
	"bufio"
	_ "embed"
	"strconv"
	"strings"
	"sync"
)

// openings_hashed.tsv is generated from the lichess-org/chess-openings
// dataset (public domain): position hash, ECO code, opening name.
//
//go:generate go run ./gen
//go:embed openings/openings_hashed.tsv
var openingsTSV string

// Opening is a named opening position.
type Opening struct {
	ECO  string `json:"eco"`
	Name string `json:"name"`
}

var (
	openingsOnce  sync.Once
	openingByHash map[int64]Opening
)

func loadOpenings() {
	openingByHash = make(map[int64]Opening, 4000)
	sc := bufio.NewScanner(strings.NewReader(openingsTSV))
	for sc.Scan() {
		cols := strings.Split(sc.Text(), "\t")
		if len(cols) != 3 {
			continue
		}
		h, err := strconv.ParseInt(cols[0], 10, 64)
		if err != nil {
			continue
		}
		openingByHash[h] = Opening{ECO: cols[1], Name: cols[2]}
	}
}

// OpeningAt returns the named opening for an exact position, if any.
func OpeningAt(hash int64) (Opening, bool) {
	openingsOnce.Do(loadOpenings)
	o, ok := openingByHash[hash]
	return o, ok
}

// ClassifyOpening names a game by the deepest named position it passed
// through. Because positions (not move orders) are matched, transpositions
// get the right name, and games from every source get the same names.
func ClassifyOpening(plies []Ply) Opening {
	openingsOnce.Do(loadOpenings)
	best := Opening{ECO: "A00", Name: "Unknown opening"}
	for _, p := range plies {
		if p.Index > 40 {
			break
		}
		if o, ok := openingByHash[p.HashAfter]; ok {
			best = o
		}
	}
	return best
}

// OpeningFamily returns the part of the name before the first colon,
// e.g. "Sicilian Defense" for "Sicilian Defense: Najdorf Variation".
func OpeningFamily(name string) string {
	if i := strings.Index(name, ":"); i >= 0 {
		return name[:i]
	}
	return name
}
