package api

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http"
	"strconv"

	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func (s *Server) handleBotHistory(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id <= 0 {
		writeError(w, http.StatusBadRequest, "bad model id")
		return
	}
	maia, err := s.store.IsMaiaBot(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Model not found.")
		return
	}
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the model family.")
		return
	}
	if maia && !s.cfg.Maia3Enabled {
		writeError(w, http.StatusServiceUnavailable, "Maia-3 model serving is disabled.")
		return
	}
	artifact, err := s.store.BotHistory(r.Context(), id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the historical policy.")
		return
	}
	etag := fmt.Sprintf(`"%x"`, sha256.Sum256(artifact))
	w.Header().Set("ETag", etag)
	w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
	if r.Header.Get("If-None-Match") == etag {
		w.WriteHeader(http.StatusNotModified)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write(artifact)
}
