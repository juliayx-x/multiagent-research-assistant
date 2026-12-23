package auth

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type fakeStore struct {
	users map[string]User
}

func newFake() *fakeStore { return &fakeStore{users: map[string]User{}} }

func (f *fakeStore) Create(_ context.Context, email, hash string) (User, error) {
	if _, ok := f.users[email]; ok {
		return User{}, ErrExists
	}
	u := User{ID: "id-" + email, Email: email, PasswordHash: hash}
	f.users[email] = u
	return u, nil
}

func (f *fakeStore) ByEmail(_ context.Context, email string) (User, error) {
	if u, ok := f.users[email]; ok {
		return u, nil
	}
	return User{}, ErrNotFound
}

func (f *fakeStore) Ping(context.Context) error { return nil }

func newHandler() (*Handler, http.Handler) {
	h := &Handler{
		Users: newFake(), Tokens: NewTokens(secret, time.Hour),
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), CookieName: "sid",
	}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /auth/register", h.Register)
	mux.HandleFunc("POST /auth/login", h.Login)
	mux.HandleFunc("POST /auth/logout", h.Logout)
	mux.Handle("GET /auth/me", h.Require(http.HandlerFunc(h.Me)))
	return h, mux
}

func post(mux http.Handler, path, body string, cookies ...*http.Cookie) *httptest.ResponseRecorder {
	req := httptest.NewRequest("POST", path, strings.NewReader(body))
	for _, c := range cookies {
		req.AddCookie(c)
	}
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	return rec
}

func sessionCookie(t *testing.T, rec *httptest.ResponseRecorder) *http.Cookie {
	t.Helper()
	for _, c := range rec.Result().Cookies() {
		if c.Name == "sid" {
			return c
		}
	}
	t.Fatalf("no session cookie (status %d, body %s)", rec.Code, rec.Body)
	return nil
}

func TestRegisterLoginMeLogout(t *testing.T) {
	_, mux := newHandler()
	rec := post(mux, "/auth/register", `{"email":"Me@Example.com","password":"correct horse"}`)
	if rec.Code != 201 {
		t.Fatalf("register %d %s", rec.Code, rec.Body)
	}
	ck := sessionCookie(t, rec)
	if !ck.HttpOnly || ck.SameSite != http.SameSiteLaxMode || ck.MaxAge <= 0 {
		t.Fatalf("cookie flags wrong: %+v", ck)
	}

	rec = post(mux, "/auth/login", `{"email":"me@example.com","password":"correct horse"}`)
	if rec.Code != 200 {
		t.Fatalf("login %d", rec.Code)
	}
	ck = sessionCookie(t, rec)

	req := httptest.NewRequest("GET", "/auth/me", nil)
	req.AddCookie(ck)
	rec = httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), "me@example.com") {
		t.Fatalf("me %d %s", rec.Code, rec.Body)
	}

	rec = post(mux, "/auth/logout", "")
	if rec.Code != 204 || sessionCookie(t, rec).MaxAge >= 0 {
		t.Fatal("logout did not clear the cookie")
	}
}

func TestBearerTokenAccepted(t *testing.T) {
	_, mux := newHandler()
	tok := sessionCookie(t, post(mux, "/auth/register", `{"email":"a@b.co","password":"password1"}`)).Value
	req := httptest.NewRequest("GET", "/auth/me", nil)
	req.Header.Set("Authorization", "Bearer "+tok)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	if rec.Code != 200 {
		t.Fatalf("bearer rejected: %d", rec.Code)
	}
}

func TestMeWithoutOrBadSession(t *testing.T) {
	_, mux := newHandler()
	for _, ck := range []*http.Cookie{nil, {Name: "sid", Value: "junk"}} {
		req := httptest.NewRequest("GET", "/auth/me", nil)
		if ck != nil {
			req.AddCookie(ck)
		}
		rec := httptest.NewRecorder()
		mux.ServeHTTP(rec, req)
		if rec.Code != 401 {
			t.Fatalf("want 401, got %d", rec.Code)
		}
	}
}

func TestBadPasswordAndUnknownUserLookAlike(t *testing.T) {
	_, mux := newHandler()
	post(mux, "/auth/register", `{"email":"a@b.co","password":"password1"}`)
	wrong := post(mux, "/auth/login", `{"email":"a@b.co","password":"nope-nope"}`)
	unknown := post(mux, "/auth/login", `{"email":"x@b.co","password":"nope-nope"}`)
	if wrong.Code != 401 || unknown.Code != 401 || wrong.Body.String() != unknown.Body.String() {
		t.Fatalf("responses differ: %d %q vs %d %q", wrong.Code, wrong.Body, unknown.Code, unknown.Body)
	}
}

func TestDuplicateEmailConflict(t *testing.T) {
	_, mux := newHandler()
	post(mux, "/auth/register", `{"email":"a@b.co","password":"password1"}`)
	if rec := post(mux, "/auth/register", `{"email":"A@b.co","password":"password2"}`); rec.Code != 409 {
		t.Fatalf("want 409, got %d", rec.Code)
	}
}

func TestRegisterValidation(t *testing.T) {
	_, mux := newHandler()
	for _, body := range []string{
		`{"email":"a@b.co","password":"short"}`,
		`{"email":"not-an-email","password":"password1"}`,
		`{"email":"a@b.co","password":"` + strings.Repeat("x", 73) + `"}`,
		`not json`,
	} {
		if rec := post(mux, "/auth/register", body); rec.Code != 400 {
			t.Fatalf("%q: want 400, got %d", body, rec.Code)
		}
	}
}

func TestPlaceholderHashCannotLogIn(t *testing.T) {
	h, mux := newHandler()
	h.Users.(*fakeStore).users["dev@local"] = User{ID: "1", Email: "dev@local", PasswordHash: "no-login-in-phase-1"}
	if rec := post(mux, "/auth/login", `{"email":"dev@local","password":"no-login-in-phase-1"}`); rec.Code != 401 {
		t.Fatalf("placeholder row allowed login: %d", rec.Code)
	}
}
