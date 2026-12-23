package auth

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"strings"
	"time"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/httpx"
)

type Handler struct {
	Users        UserStore
	Tokens       *Tokens
	Log          *slog.Logger
	CookieName   string
	CookieSecure bool
}

type credentials struct {
	Email    string `json:"email"`
	Password string `json:"password"`
}

type userView struct {
	ID    string `json:"id"`
	Email string `json:"email"`
}

func readCreds(w http.ResponseWriter, r *http.Request) (credentials, bool) {
	var c credentials
	r.Body = http.MaxBytesReader(w, r.Body, 4<<10)
	if err := json.NewDecoder(r.Body).Decode(&c); err != nil {
		httpx.Error(w, http.StatusBadRequest, "invalid request body")
		return c, false
	}
	return c, true
}

func (h *Handler) setSession(w http.ResponseWriter, u User) bool {
	tok, exp, err := h.Tokens.Issue(u.ID, u.Email)
	if err != nil {
		httpx.Error(w, http.StatusInternalServerError, "could not start a session")
		return false
	}
	http.SetCookie(w, &http.Cookie{
		Name: h.CookieName, Value: tok, Path: "/", Expires: exp, MaxAge: int(time.Until(exp).Seconds()),
		HttpOnly: true, Secure: h.CookieSecure, SameSite: http.SameSiteLaxMode,
	})
	return true
}

func (h *Handler) Register(w http.ResponseWriter, r *http.Request) {
	c, ok := readCreds(w, r)
	if !ok {
		return
	}
	email, err := NormalizeEmail(c.Email)
	if err != nil {
		httpx.Error(w, http.StatusBadRequest, err.Error())
		return
	}
	hash, err := HashPassword(c.Password)
	if err != nil {
		httpx.Error(w, http.StatusBadRequest, err.Error())
		return
	}
	u, err := h.Users.Create(r.Context(), email, hash)
	switch {
	case errors.Is(err, ErrExists):
		httpx.Error(w, http.StatusConflict, "that email is already registered")
		return
	case err != nil:
		h.Log.Error("register failed", "err", err)
		httpx.Error(w, http.StatusInternalServerError, "could not register")
		return
	}
	if h.setSession(w, u) {
		httpx.JSON(w, http.StatusCreated, userView{u.ID, u.Email})
	}
}

func (h *Handler) Login(w http.ResponseWriter, r *http.Request) {
	c, ok := readCreds(w, r)
	if !ok {
		return
	}
	email := strings.ToLower(strings.TrimSpace(c.Email))
	u, err := h.Users.ByEmail(r.Context(), email)
	hash := string(dummyHash)
	if err == nil {
		hash = u.PasswordHash
	} else if !errors.Is(err, ErrNotFound) {
		h.Log.Error("login lookup failed", "err", err)
		httpx.Error(w, http.StatusInternalServerError, "could not log in")
		return
	}
	// always run bcrypt, so unknown emails and wrong passwords look the same
	if !CheckPassword(hash, c.Password) || err != nil {
		httpx.Error(w, http.StatusUnauthorized, "wrong email or password")
		return
	}
	if h.setSession(w, u) {
		httpx.JSON(w, http.StatusOK, userView{u.ID, u.Email})
	}
}

// Logout clears the cookie. Tokens are stateless, so a copied token stays valid until it
// expires (documented trade-off; a deny list in redis would fix it).
func (h *Handler) Logout(w http.ResponseWriter, r *http.Request) {
	http.SetCookie(w, &http.Cookie{
		Name: h.CookieName, Value: "", Path: "/", MaxAge: -1,
		HttpOnly: true, Secure: h.CookieSecure, SameSite: http.SameSiteLaxMode,
	})
	w.WriteHeader(http.StatusNoContent)
}

func (h *Handler) Me(w http.ResponseWriter, r *http.Request) {
	u, ok := FromContext(r.Context())
	if !ok {
		httpx.Error(w, http.StatusUnauthorized, "not signed in")
		return
	}
	httpx.JSON(w, http.StatusOK, userView{u.ID, u.Email})
}

type ctxKey struct{}

func FromContext(ctx context.Context) (User, bool) {
	u, ok := ctx.Value(ctxKey{}).(User)
	return u, ok
}

// Require lets a request through only with a valid session: the cookie, or
// "Authorization: Bearer <token>" for curl and tests. It stores the user in the context.
func (h *Handler) Require(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw := ""
		if ck, err := r.Cookie(h.CookieName); err == nil {
			raw = ck.Value
		}
		if a := r.Header.Get("Authorization"); strings.HasPrefix(a, "Bearer ") {
			raw = strings.TrimSpace(a[len("Bearer "):])
		}
		claims, err := h.Tokens.Verify(raw)
		if raw == "" || err != nil {
			httpx.Error(w, http.StatusUnauthorized, "not signed in")
			return
		}
		httpx.MetaFrom(r.Context()).UserID = claims.Subject
		ctx := context.WithValue(r.Context(), ctxKey{}, User{ID: claims.Subject, Email: claims.Email})
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

// WithUser stores a user in the context the way Require does (used by other packages' tests).
func WithUser(ctx context.Context, u User) context.Context {
	return context.WithValue(ctx, ctxKey{}, u)
}
