package server

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/cookiejar"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/auth"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/config"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/proxy"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/ratelimit"
)

type memUsers struct {
	mu sync.Mutex
	m  map[string]auth.User
}

func (s *memUsers) Create(_ context.Context, email, hash string) (auth.User, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := s.m[email]; ok {
		return auth.User{}, auth.ErrExists
	}
	u := auth.User{ID: "id-" + email, Email: email, PasswordHash: hash}
	s.m[email] = u
	return u, nil
}
func (s *memUsers) ByEmail(_ context.Context, email string) (auth.User, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if u, ok := s.m[email]; ok {
		return u, nil
	}
	return auth.User{}, auth.ErrNotFound
}
func (s *memUsers) Ping(context.Context) error { return nil }

type memLimiter struct {
	mu     sync.Mutex
	counts map[string]int
}

func (l *memLimiter) Allow(_ context.Context, key string, limit int, _ time.Duration) (ratelimit.Result, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.counts[key]++
	if l.counts[key] > limit {
		return ratelimit.Result{RetryAfter: 30 * time.Second}, nil
	}
	return ratelimit.Result{Allowed: true}, nil
}

type rig struct {
	gw     *httptest.Server
	client *http.Client
	seen   chan http.Header // headers the agent received
}

func newRig(t *testing.T, mutate func(*config.Config), checks ...Check) *rig {
	t.Helper()
	seen := make(chan http.Header, 16)
	agent := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen <- r.Header.Clone()
		io.WriteString(w, r.URL.Path)
	}))
	t.Cleanup(agent.Close)

	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	cfg := config.Config{
		CookieName: "sid", TokenTTL: time.Hour, MaxUploadBytes: 100,
		QueryLimit: 2, UploadLimit: 1, LoginLimit: 3, RegisterLimit: 100,
	}
	if mutate != nil {
		mutate(&cfg)
	}
	p, err := proxy.New(agent.URL, cfg.MaxUploadBytes, log)
	if err != nil {
		t.Fatal(err)
	}
	h := server(t, cfg, log, p, checks)
	gw := httptest.NewServer(h)
	t.Cleanup(gw.Close)
	jar, _ := cookiejar.New(nil)
	return &rig{gw: gw, client: &http.Client{Jar: jar}, seen: seen}
}

func server(t *testing.T, cfg config.Config, log *slog.Logger, p http.Handler, checks []Check) http.Handler {
	return New(Deps{
		Config: cfg, Log: log, Proxy: p, Checks: checks,
		Limiter: &memLimiter{counts: map[string]int{}},
		Auth: &auth.Handler{
			Users: &memUsers{m: map[string]auth.User{}}, Tokens: auth.NewTokens([]byte(strings.Repeat("k", 32)), time.Hour),
			Log: log, CookieName: cfg.CookieName,
		},
	})
}

func (r *rig) do(t *testing.T, method, path, body string, hdr map[string]string) *http.Response {
	t.Helper()
	req, _ := http.NewRequest(method, r.gw.URL+path, strings.NewReader(body))
	for k, v := range hdr {
		req.Header.Set(k, v)
	}
	res, err := r.client.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { res.Body.Close() })
	return res
}

func (r *rig) register(t *testing.T, email string) {
	t.Helper()
	res := r.do(t, "POST", "/auth/register", `{"email":"`+email+`","password":"password123"}`, nil)
	if res.StatusCode != 201 {
		t.Fatalf("register: %d", res.StatusCode)
	}
}

func TestAPIRequiresLogin(t *testing.T) {
	r := newRig(t, nil)
	if res := r.do(t, "GET", "/api/documents", "", nil); res.StatusCode != 401 {
		t.Fatalf("want 401, got %d", res.StatusCode)
	}
	select {
	case <-r.seen:
		t.Fatal("unauthenticated request reached the agent")
	default:
	}
}

func TestLoggedInRequestIsProxiedWithVerifiedIdentity(t *testing.T) {
	r := newRig(t, nil)
	r.register(t, "real@user.co")
	res := r.do(t, "GET", "/api/documents", "", map[string]string{
		"X-User-Email": "someone@else", "X-Request-Id": "trace-9",
	})
	b, _ := io.ReadAll(res.Body)
	h := <-r.seen
	if res.StatusCode != 200 || string(b) != "/documents" {
		t.Fatalf("got %d %q", res.StatusCode, b)
	}
	if h.Get("X-User-Email") != "real@user.co" {
		t.Fatalf("agent saw X-User-Email %q", h.Get("X-User-Email"))
	}
	if h.Get("X-Request-Id") != "trace-9" || res.Header.Get("X-Request-Id") != "trace-9" {
		t.Fatal("request id not propagated")
	}
}

func TestQueryRateLimit(t *testing.T) {
	r := newRig(t, nil)
	r.register(t, "a@b.co")
	for i := 0; i < 2; i++ {
		if res := r.do(t, "POST", "/api/query", `{}`, nil); res.StatusCode != 200 {
			t.Fatalf("query %d: %d", i, res.StatusCode)
		}
	}
	res := r.do(t, "POST", "/api/query", `{}`, nil)
	if res.StatusCode != 429 || res.Header.Get("Retry-After") != "30" {
		t.Fatalf("got %d retry-after %q", res.StatusCode, res.Header.Get("Retry-After"))
	}
	// uploads have their own budget
	if res := r.do(t, "POST", "/api/documents", `x`, nil); res.StatusCode != 200 {
		t.Fatalf("upload counted against query limit: %d", res.StatusCode)
	}
}

func TestLoginRateLimitPerIP(t *testing.T) {
	r := newRig(t, nil)
	r.register(t, "a@b.co")
	bad := `{"email":"a@b.co","password":"wrong-wrong"}`
	for i := 0; i < 3; i++ {
		if res := r.do(t, "POST", "/auth/login", bad, nil); res.StatusCode != 401 {
			t.Fatalf("attempt %d: %d", i, res.StatusCode)
		}
	}
	if res := r.do(t, "POST", "/auth/login", bad, nil); res.StatusCode != 429 {
		t.Fatalf("want 429, got %d", res.StatusCode)
	}
}

func TestUploadTooLargeThroughGateway(t *testing.T) {
	r := newRig(t, nil)
	r.register(t, "a@b.co")
	res := r.do(t, "POST", "/api/documents", strings.Repeat("x", 500), nil)
	if res.StatusCode != 413 {
		t.Fatalf("want 413, got %d", res.StatusCode)
	}
}

func TestHealthAndReadiness(t *testing.T) {
	up := newRig(t, nil, Check{"db", func(context.Context) error { return nil }})
	if res := up.do(t, "GET", "/healthz", "", nil); res.StatusCode != 200 {
		t.Fatalf("healthz %d", res.StatusCode)
	}
	if res := up.do(t, "GET", "/readyz", "", nil); res.StatusCode != 200 {
		t.Fatalf("readyz %d", res.StatusCode)
	}
	down := newRig(t, nil, Check{"redis", func(context.Context) error { return errors.New("no") }})
	if res := down.do(t, "GET", "/readyz", "", nil); res.StatusCode != 503 {
		t.Fatalf("readyz with a failing check: %d", res.StatusCode)
	}
	if res := down.do(t, "GET", "/healthz", "", nil); res.StatusCode != 200 {
		t.Fatal("liveness must not depend on dependencies")
	}
}

func TestSecurityHeadersPresent(t *testing.T) {
	r := newRig(t, nil)
	if res := r.do(t, "GET", "/healthz", "", nil); res.Header.Get("X-Frame-Options") != "DENY" {
		t.Fatal("missing security headers")
	}
}
