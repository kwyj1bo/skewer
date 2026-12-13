package api

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// LichessOAuth implements "Sign in with Lichess" (OAuth 2.0 authorization
// code flow with PKCE). Lichess needs no client registration or secret;
// PKCE proves the token request comes from whoever started the login.
// Skewer asks for no scopes and throws the access token away after reading
// the account: it only needs to know who the user is.
type LichessOAuth struct {
	BaseURL   string
	ClientID  string
	PublicURL string
	HTTP      *http.Client
}

const (
	sessionCookie = "skewer_session"
	sessionTTL    = 30 * 24 * time.Hour
)

// User is a signed-in user.
type User struct {
	ID       int64  `json:"id"`
	Username string `json:"username"`
}

func userFrom(ctx context.Context) *User {
	u, _ := ctx.Value(keyUser).(*User)
	return u
}

func randomToken(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}

func hashToken(t string) []byte {
	h := sha256.Sum256([]byte(t))
	return h[:]
}

func (o *LichessOAuth) redirectURI() string { return o.PublicURL + "/api/auth/lichess/callback" }

// safeReturnTo only allows local paths, so the login can't be used as an
// open redirect.
func safeReturnTo(p string) string {
	if !strings.HasPrefix(p, "/") || strings.HasPrefix(p, "//") || strings.Contains(p, "\\") {
		return "/"
	}
	return p
}

func (s *Server) handleLogin(w http.ResponseWriter, r *http.Request) {
	state := randomToken(24)
	verifier := randomToken(48)
	challenge := sha256.Sum256([]byte(verifier))
	returnTo := safeReturnTo(r.URL.Query().Get("returnTo"))
	if _, err := s.store.Pool.Exec(r.Context(), `INSERT INTO oauth_states (state, verifier, return_to) VALUES ($1, $2, $3)`, state, verifier, returnTo); err != nil {
		writeError(w, http.StatusInternalServerError, "Could not start sign-in.")
		return
	}
	q := url.Values{}
	q.Set("response_type", "code")
	q.Set("client_id", s.oauth.ClientID)
	q.Set("redirect_uri", s.oauth.redirectURI())
	q.Set("code_challenge_method", "S256")
	q.Set("code_challenge", base64.RawURLEncoding.EncodeToString(challenge[:]))
	q.Set("state", state)
	http.Redirect(w, r, s.oauth.BaseURL+"/oauth?"+q.Encode(), http.StatusFound)
}

func (s *Server) handleCallback(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	state, code := r.URL.Query().Get("state"), r.URL.Query().Get("code")
	if state == "" || code == "" {
		http.Redirect(w, r, s.cfg.PublicURL+"/?signin=cancelled", http.StatusFound)
		return
	}
	var verifier, returnTo string
	// One-time use: delete the state as it is read; ignore stale states.
	err := s.store.Pool.QueryRow(ctx, `DELETE FROM oauth_states WHERE state = $1 AND created_at > now() - interval '10 minutes'
		RETURNING verifier, return_to`, state).Scan(&verifier, &returnTo)
	if err != nil {
		http.Redirect(w, r, s.cfg.PublicURL+"/?signin=expired", http.StatusFound)
		return
	}
	token, err := s.oauth.exchange(ctx, code, verifier)
	if err != nil {
		s.log.Warn("lichess token exchange failed", "err", err)
		http.Redirect(w, r, s.cfg.PublicURL+"/?signin=failed", http.StatusFound)
		return
	}
	id, username, err := s.oauth.account(ctx, token)
	if err != nil {
		s.log.Warn("lichess account fetch failed", "err", err)
		http.Redirect(w, r, s.cfg.PublicURL+"/?signin=failed", http.StatusFound)
		return
	}
	var userID int64
	if err := s.store.Pool.QueryRow(ctx, `INSERT INTO users (lichess_id, lichess_username) VALUES ($1, $2)
		ON CONFLICT (lichess_id) DO UPDATE SET lichess_username = EXCLUDED.lichess_username RETURNING id`, id, username).Scan(&userID); err != nil {
		writeError(w, http.StatusInternalServerError, "Could not save the user.")
		return
	}
	sess := randomToken(32)
	if _, err := s.store.Pool.Exec(ctx, `INSERT INTO sessions (id_hash, user_id, expires_at) VALUES ($1, $2, $3)`,
		hashToken(sess), userID, time.Now().Add(sessionTTL)); err != nil {
		writeError(w, http.StatusInternalServerError, "Could not create the session.")
		return
	}
	http.SetCookie(w, &http.Cookie{Name: sessionCookie, Value: sess, Path: "/", HttpOnly: true, Secure: s.cfg.CookieSecure,
		SameSite: http.SameSiteLaxMode, MaxAge: int(sessionTTL.Seconds())})
	http.Redirect(w, r, s.cfg.PublicURL+safeReturnTo(returnTo), http.StatusFound)
}

func (o *LichessOAuth) client() *http.Client {
	if o.HTTP != nil {
		return o.HTTP
	}
	return &http.Client{Timeout: 10 * time.Second}
}

func (o *LichessOAuth) exchange(ctx context.Context, code, verifier string) (string, error) {
	form := url.Values{}
	form.Set("grant_type", "authorization_code")
	form.Set("code", code)
	form.Set("code_verifier", verifier)
	form.Set("redirect_uri", o.redirectURI())
	form.Set("client_id", o.ClientID)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, o.BaseURL+"/api/token", strings.NewReader(form.Encode()))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := o.client().Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("token endpoint status %d", resp.StatusCode)
	}
	var body struct {
		AccessToken string `json:"access_token"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil || body.AccessToken == "" {
		return "", errors.New("no access token")
	}
	return body.AccessToken, nil
}

func (o *LichessOAuth) account(ctx context.Context, token string) (id, username string, err error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, o.BaseURL+"/api/account", nil)
	if err != nil {
		return "", "", err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	resp, err := o.client().Do(req)
	if err != nil {
		return "", "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", "", fmt.Errorf("account status %d", resp.StatusCode)
	}
	var body struct {
		ID       string `json:"id"`
		Username string `json:"username"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil || body.ID == "" {
		return "", "", errors.New("bad account response")
	}
	return body.ID, body.Username, nil
}

// withSession loads the signed-in user, if any, into the request context.
func (s *Server) withSession(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, err := r.Cookie(sessionCookie)
		if err != nil || c.Value == "" {
			next.ServeHTTP(w, r)
			return
		}
		var u User
		err = s.store.Pool.QueryRow(r.Context(), `SELECT u.id, u.lichess_username FROM sessions s JOIN users u ON u.id = s.user_id
			WHERE s.id_hash = $1 AND s.expires_at > now()`, hashToken(c.Value)).Scan(&u.ID, &u.Username)
		if err != nil {
			if !errors.Is(err, pgx.ErrNoRows) {
				s.log.Warn("session lookup", "err", err)
			}
			next.ServeHTTP(w, r)
			return
		}
		next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), keyUser, &u)))
	})
}

func (s *Server) handleLogout(w http.ResponseWriter, r *http.Request) {
	if c, err := r.Cookie(sessionCookie); err == nil {
		_, _ = s.store.Pool.Exec(r.Context(), `DELETE FROM sessions WHERE id_hash = $1`, hashToken(c.Value))
	}
	http.SetCookie(w, &http.Cookie{Name: sessionCookie, Value: "", Path: "/", HttpOnly: true, Secure: s.cfg.CookieSecure, MaxAge: -1})
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *Server) handleMe(w http.ResponseWriter, r *http.Request) {
	u := userFrom(r.Context())
	if u == nil {
		writeJSON(w, http.StatusOK, map[string]any{"user": nil})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"user": u})
}
