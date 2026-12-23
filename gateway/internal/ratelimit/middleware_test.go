package ratelimit

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type fake struct {
	counts map[string]int
	err    error
}

func (f *fake) Allow(_ context.Context, key string, limit int, _ time.Duration) (Result, error) {
	if f.err != nil {
		return Result{}, f.err
	}
	f.counts[key]++
	if f.counts[key] > limit {
		return Result{RetryAfter: 42 * time.Second}, nil
	}
	return Result{Allowed: true}, nil
}

var quiet = slog.New(slog.NewTextHandler(io.Discard, nil))

func rule(limit int) Rule {
	return Rule{
		Name: "q", Limit: limit, Window: time.Minute,
		Match: func(r *http.Request) bool { return r.URL.Path == "/limited" },
		Key:   func(r *http.Request) string { return r.Header.Get("X-Who") },
	}
}

func do(h http.Handler, path, who string) *httptest.ResponseRecorder {
	req := httptest.NewRequest("GET", path, nil)
	req.Header.Set("X-Who", who)
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func ok() http.Handler { return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}) }

func TestBlocksOverLimitWithRetryAfter(t *testing.T) {
	h := Middleware(&fake{counts: map[string]int{}}, quiet, rule(2))(ok())
	for i := 0; i < 2; i++ {
		if rec := do(h, "/limited", "alice"); rec.Code != 200 {
			t.Fatalf("request %d: %d", i, rec.Code)
		}
	}
	rec := do(h, "/limited", "alice")
	if rec.Code != 429 || rec.Header().Get("Retry-After") != "42" {
		t.Fatalf("got %d retry-after %q", rec.Code, rec.Header().Get("Retry-After"))
	}
	// other users and other routes are unaffected
	if do(h, "/limited", "bob").Code != 200 || do(h, "/other", "alice").Code != 200 {
		t.Fatal("limit leaked across keys or routes")
	}
}

func TestFailsOpenWhenLimiterErrors(t *testing.T) {
	h := Middleware(&fake{err: errors.New("redis down")}, quiet, rule(1))(ok())
	for i := 0; i < 3; i++ {
		if do(h, "/limited", "alice").Code != 200 {
			t.Fatal("request blocked while limiter was down")
		}
	}
}

func TestZeroLimitDisablesRule(t *testing.T) {
	h := Middleware(&fake{counts: map[string]int{}}, quiet, rule(0))(ok())
	for i := 0; i < 5; i++ {
		if do(h, "/limited", "a").Code != 200 {
			t.Fatal("disabled rule blocked")
		}
	}
}

func TestClientIP(t *testing.T) {
	r := httptest.NewRequest("GET", "/", nil)
	r.RemoteAddr = "10.0.0.5:4444"
	r.Header.Set("X-Forwarded-For", "1.2.3.4, 10.0.0.1")
	if ClientIP(r, false) != "10.0.0.5" || ClientIP(r, true) != "1.2.3.4" {
		t.Fatal("wrong client ip")
	}
}
