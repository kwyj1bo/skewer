package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
)

type watchReq struct {
	PlayerID  int64  `json:"playerId"`
	TimeClass string `json:"timeClass"`
}

type watchItem struct {
	PlayerID      int64           `json:"playerId"`
	Platform      string          `json:"platform"`
	Username      string          `json:"username"`
	TimeClass     string          `json:"timeClass"`
	Since         time.Time       `json:"since"`
	LatestScoutID *string         `json:"latestScoutId"`
	Unread        int             `json:"unread"`
	LastChanges   json.RawMessage `json:"lastChanges"`
	LastChangedAt *time.Time      `json:"lastChangedAt"`
}

const maxWatched = 30

// requireUser writes 401 and returns nil when nobody is signed in.
func requireUser(w http.ResponseWriter, r *http.Request) *User {
	u := userFrom(r.Context())
	if u == nil {
		writeError(w, http.StatusUnauthorized, "Sign in with Lichess to follow players.")
	}
	return u
}

func (s *Server) handleWatch(w http.ResponseWriter, r *http.Request) {
	u := requireUser(w, r)
	if u == nil {
		return
	}
	var req watchReq
	if err := readJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if req.TimeClass == "" {
		req.TimeClass = "all"
	}
	if !sources.ValidTimeClass(req.TimeClass) {
		writeError(w, http.StatusBadRequest, "Unknown time class.")
		return
	}
	p, err := s.store.PlayerByID(r.Context(), req.PlayerID)
	if err != nil || p.Platform == sources.PlatformUpload {
		writeError(w, http.StatusNotFound, "Scout the player first; uploaded games can't be followed.")
		return
	}
	tag, err := s.store.Pool.Exec(r.Context(), `INSERT INTO watchlist (user_id, player_id, time_class)
		SELECT $1, $2, $3 WHERE (SELECT count(*) FROM watchlist WHERE user_id = $1) < $4
		ON CONFLICT (user_id, player_id) DO UPDATE SET time_class = EXCLUDED.time_class`, u.ID, p.ID, req.TimeClass, maxWatched)
	if err == nil && tag.RowsAffected() == 0 {
		writeError(w, http.StatusConflict, "You can follow up to 30 players.")
		return
	}
	if err != nil {
		s.log.Error("watch", "err", err)
		writeError(w, http.StatusInternalServerError, "Could not follow the player.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"following": true})
}

func (s *Server) handleUnwatch(w http.ResponseWriter, r *http.Request) {
	u := requireUser(w, r)
	if u == nil {
		return
	}
	id, err := strconv.ParseInt(r.PathValue("player"), 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "Bad player id.")
		return
	}
	if _, err := s.store.Pool.Exec(r.Context(), `DELETE FROM watchlist WHERE user_id = $1 AND player_id = $2`, u.ID, id); err != nil {
		writeError(w, http.StatusInternalServerError, "Could not unfollow the player.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"following": false})
}

func (s *Server) handleWatchlist(w http.ResponseWriter, r *http.Request) {
	u := requireUser(w, r)
	if u == nil {
		return
	}
	rows, err := s.store.Pool.Query(r.Context(), `
		SELECT w.player_id, p.platform, p.username, w.time_class, w.created_at,
		       (SELECT id::text FROM scouts sc WHERE sc.player_id = w.player_id AND sc.status = 'done' ORDER BY finished_at DESC LIMIT 1),
		       (SELECT count(*) FROM notifications n WHERE n.user_id = w.user_id AND n.player_id = w.player_id AND n.read_at IS NULL),
		       ln.changes, ln.created_at
		FROM watchlist w JOIN players p ON p.id = w.player_id
		LEFT JOIN LATERAL (SELECT changes, created_at FROM notifications n
		                   WHERE n.user_id = w.user_id AND n.player_id = w.player_id ORDER BY created_at DESC LIMIT 1) ln ON true
		WHERE w.user_id = $1 ORDER BY ln.created_at DESC NULLS LAST, w.created_at DESC`, u.ID)
	if err != nil {
		s.log.Error("watchlist", "err", err)
		writeError(w, http.StatusInternalServerError, "Could not load your watchlist.")
		return
	}
	items, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (watchItem, error) {
		var it watchItem
		err := row.Scan(&it.PlayerID, &it.Platform, &it.Username, &it.TimeClass, &it.Since, &it.LatestScoutID, &it.Unread, &it.LastChanges, &it.LastChangedAt)
		return it, err
	})
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		writeError(w, http.StatusInternalServerError, "Could not load your watchlist.")
		return
	}
	if items == nil {
		items = []watchItem{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items})
}

func (s *Server) handleReadNotifications(w http.ResponseWriter, r *http.Request) {
	u := requireUser(w, r)
	if u == nil {
		return
	}
	var req struct {
		PlayerID int64 `json:"playerId"`
	}
	if err := readJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	_, err := s.store.Pool.Exec(r.Context(), `UPDATE notifications SET read_at = now() WHERE user_id = $1 AND player_id = $2 AND read_at IS NULL`, u.ID, req.PlayerID)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not update notifications.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}
