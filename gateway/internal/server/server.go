// Package server wires routes and middleware together.
package server

import (
	"log/slog"
	"net/http"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/auth"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/config"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/ratelimit"
	"time"
)

type Deps struct {
	Config  config.Config
	Log     *slog.Logger
	Auth    *auth.Handler
	Limiter ratelimit.Limiter
	Proxy   http.Handler
	Checks  []Check
}

func isPost(path string) func(*http.Request) bool {
	return func(r *http.Request) bool { return r.Method == http.MethodPost && r.URL.Path == path }
}

// New builds the whole handler tree. CORS is intentionally absent: the browser talks to the
// gateway through the vite dev proxy (or a same-origin reverse proxy in prod), so every
// request is same-origin.
func New(d Deps) http.Handler {
	cfg := d.Config
	ip := func(r *http.Request) string { return ratelimit.ClientIP(r, cfg.TrustProxy) }
	user := func(r *http.Request) string {
		u, _ := auth.FromContext(r.Context())
		return u.ID
	}

	// per ip, before auth: brute force protection on the two unauthenticated write routes
	authLimits := ratelimit.Middleware(d.Limiter, d.Log,
		ratelimit.Rule{Name: "login", Limit: cfg.LoginLimit, Window: time.Minute, Match: isPost("/auth/login"), Key: ip},
		ratelimit.Rule{Name: "register", Limit: cfg.RegisterLimit, Window: time.Minute, Match: isPost("/auth/register"), Key: ip},
	)
	// per user, after auth
	apiLimits := ratelimit.Middleware(d.Limiter, d.Log,
		ratelimit.Rule{Name: "query", Limit: cfg.QueryLimit, Window: time.Minute, Match: isPost("/api/query"), Key: user},
		ratelimit.Rule{Name: "upload", Limit: cfg.UploadLimit, Window: time.Minute, Match: isPost("/api/documents"), Key: user},
	)

	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", Healthz)
	mux.HandleFunc("GET /readyz", Readyz(d.Checks))
	mux.Handle("POST /auth/register", authLimits(http.HandlerFunc(d.Auth.Register)))
	mux.Handle("POST /auth/login", authLimits(http.HandlerFunc(d.Auth.Login)))
	mux.HandleFunc("POST /auth/logout", d.Auth.Logout)
	mux.Handle("GET /auth/me", d.Auth.Require(http.HandlerFunc(d.Auth.Me)))
	mux.Handle("/api/", d.Auth.Require(apiLimits(d.Proxy)))

	var h http.Handler = mux
	h = SecurityHeaders(h)
	h = Recover(d.Log)(h)
	h = Logging(d.Log)(h)
	return RequestID(h)
}
