package engine

import "sort"

// completeLines retains scored roots displaced by a partial MultiPV iteration.
// A retained line keeps its original depth rather than claiming a newer search.
func completeLines(latest map[int]Line, byMove map[string]Line, limit int) []Line {
	lines := collect(latest, limit)
	seen := make(map[string]bool, len(lines))
	for _, line := range lines {
		seen[line.Move] = true
	}
	remaining := make([]Line, 0, len(byMove))
	for move, line := range byMove {
		if !seen[move] {
			remaining = append(remaining, line)
		}
	}
	sort.Slice(remaining, func(i, j int) bool {
		if remaining[i].Depth != remaining[j].Depth {
			return remaining[i].Depth > remaining[j].Depth
		}
		return remaining[i].Move < remaining[j].Move
	})
	for _, line := range remaining {
		if len(lines) >= limit {
			break
		}
		lines = append(lines, line)
	}
	return lines
}
