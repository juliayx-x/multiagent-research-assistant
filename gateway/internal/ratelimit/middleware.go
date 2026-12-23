package ratelimit

import (
	"log/slog"
	"math"
	"net"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/httpx"
)

// Rule limits the requests that Match accepts, counted per Key(r).
type Rule struct {
	Name   string
	Limit  int // 0 turns the rule off
	Window time.Duration
	Match  func(*http.Request) bool
	Key    func(*http.Request) string
}

// Middleware applies the rules in order. If redis fails it lets the request through and logs
// a warning: a limiter outage should not take login and search down with it (fail open).
func Middleware(l Limiter, log *slog.Logger, rules ...Rule) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			for _, rule := range rules {
				if rule.Limit <= 0 || !rule.Match(r) {
					continue
				}
				res, err := l.Allow(r.Context(), rule.Name+":"+rule.Key(r), rule.Limit, rule.Window)
				if err != nil {
					log.Warn("rate limiter unavailable, allowing request", "rule", rule.Name, "err", err,
						"request_id", httpx.RequestID(r.Context()))
					continue
				}
				if !res.Allowed {
					secs := int(math.Ceil(res.RetryAfter.Seconds()))
					if secs < 1 {
						secs = 1
					}
					w.Header().Set("Retry-After", strconv.Itoa(secs))
					httpx.Error(w, http.StatusTooManyRequests, "too many requests, try again in "+strconv.Itoa(secs)+"s")
					return
				}
			}
			next.ServeHTTP(w, r)
		})
	}
}

// ClientIP is the peer address, or with trustProxy the first X-Forwarded-For entry
// (only turn that on behind a proxy you control, or clients can pick their own key).
func ClientIP(r *http.Request, trustProxy bool) string {
	if trustProxy {
		if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
			return strings.TrimSpace(strings.Split(xff, ",")[0])
		}
	}
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}
