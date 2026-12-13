package api

import (
	"encoding/json"
	"net/http"
	"strconv"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
)

type similarMistake struct {
	GameID     int64              `json:"gameId"`
	Ply        int                `json:"ply"`
	FEN        string             `json:"fen"`
	Played     string             `json:"played"`
	PlayedUCI  string             `json:"playedUci"`
	Best       string             `json:"best,omitempty"`
	BestUCI    string             `json:"bestUci,omitempty"`
	Judgement  string             `json:"judgement"`
	GameURL    string             `json:"gameUrl"`
	Similarity float64            `json:"similarity"`
	Missed     map[string]float64 `json:"missed"`
}

// handleSimilarMistakes finds the player's other mistakes whose positions
// look most alike to the network (cosine distance on the theme-model
// embedding, served by the pgvector HNSW index).
func (s *Server) handleSimilarMistakes(w http.ResponseWriter, r *http.Request) {
	gameID, err1 := strconv.ParseInt(r.PathValue("game"), 10, 64)
	ply, err2 := strconv.Atoi(r.PathValue("ply"))
	if err1 != nil || err2 != nil {
		writeError(w, http.StatusBadRequest, "bad game or ply")
		return
	}
	limit := 5
	if v, err := strconv.Atoi(r.URL.Query().Get("limit")); err == nil && v > 0 && v <= 20 {
		limit = v
	}
	rows, err := s.store.Pool.Query(r.Context(), `
		WITH q AS (SELECT player_id, embedding FROM mistake_embeddings WHERE game_id = $1 AND ply = $2)
		SELECT e.game_id, e.ply, p.fen, m.played_uci, coalesce(m.best_uci, ''), m.judgement, g.url,
		       1 - (e.embedding <=> q.embedding), e.missed
		FROM q JOIN mistake_embeddings e ON e.player_id = q.player_id AND NOT (e.game_id = $1 AND e.ply = $2)
		JOIN mistakes m ON m.game_id = e.game_id AND m.ply = e.ply
		JOIN positions p ON p.hash = m.hash_before
		JOIN games g ON g.id = e.game_id
		ORDER BY e.embedding <=> q.embedding
		LIMIT $3`, gameID, ply, limit)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not search.")
		return
	}
	defer rows.Close()
	out := []similarMistake{}
	for rows.Next() {
		var m similarMistake
		var missed []byte
		if err := rows.Scan(&m.GameID, &m.Ply, &m.FEN, &m.PlayedUCI, &m.BestUCI, &m.Judgement, &m.GameURL, &m.Similarity, &missed); err != nil {
			writeError(w, http.StatusInternalServerError, "Could not search.")
			return
		}
		_ = json.Unmarshal(missed, &m.Missed)
		if pos, err := chessx.ParseFEN(m.FEN); err == nil {
			m.Played, _ = chessx.UCIToSAN(pos, m.PlayedUCI)
			if m.BestUCI != "" {
				m.Best, _ = chessx.UCIToSAN(pos, m.BestUCI)
			}
		}
		m.FEN = chessx.FullFEN(m.FEN)
		out = append(out, m)
	}
	writeJSON(w, http.StatusOK, map[string]any{"similar": out})
}
