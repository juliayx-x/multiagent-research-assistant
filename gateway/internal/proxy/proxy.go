// Package proxy forwards authenticated /api/* requests to the agent service.
package proxy

import (
	"errors"
	"log/slog"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strings"
	"time"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/auth"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/httpx"
)

const prefix = "/api"

// New returns a handler that strips /api and forwards to agentURL. It must sit behind the
// auth middleware: the agent trusts X-User-Email, so the gateway always replaces that header
// with the email from the verified token.
func New(agentURL string, maxBodyBytes int64, log *slog.Logger) (http.Handler, error) {
	target, err := url.Parse(agentURL)
	if err != nil {
		return nil, err
	}

	transport := http.DefaultTransport.(*http.Transport).Clone()
	// only the wait for the first response byte is limited. There is deliberately no total
	// timeout: a streamed answer can take minutes and must not be cut off.
	transport.ResponseHeaderTimeout = 2 * time.Minute
	transport.DisableCompression = true

	rp := &httputil.ReverseProxy{
		Transport: transport,
		// -1 flushes after every write, so each sse event reaches the browser immediately
		// instead of sitting in a buffer until the answer is finished.
		FlushInterval: -1,
		Rewrite: func(pr *httputil.ProxyRequest) {
			pr.SetURL(target)
			pr.Out.URL.Path = stripPrefix(pr.In.URL.Path)
			if pr.In.URL.RawPath != "" {
				pr.Out.URL.RawPath = stripPrefix(pr.In.URL.RawPath)
			}
			pr.Out.Host = target.Host

			h := pr.Out.Header
			// never trust identity or session material from the client
			h.Del("X-User-Email")
			h.Del("Cookie")
			h.Del("Authorization")
			h.Set("Accept-Encoding", "identity") // no gzip: it would buffer event streams
			if u, ok := auth.FromContext(pr.In.Context()); ok {
				h.Set("X-User-Email", u.Email)
			}
			if id := httpx.RequestID(pr.In.Context()); id != "" {
				h.Set("X-Request-Id", id)
			}
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			var tooBig *http.MaxBytesError
			switch {
			case errors.As(err, &tooBig):
				httpx.Error(w, http.StatusRequestEntityTooLarge, "upload too large")
			case r.Context().Err() != nil:
				// the client went away; nobody is left to answer
			default:
				log.Error("agent unreachable", "err", err, "request_id", httpx.RequestID(r.Context()))
				httpx.Error(w, http.StatusBadGateway, "the agent service is unavailable")
			}
		},
	}

	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.ContentLength > maxBodyBytes {
			httpx.Error(w, http.StatusRequestEntityTooLarge, "upload too large")
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes) // also covers chunked bodies with no length
		rp.ServeHTTP(w, r)
	}), nil
}

func stripPrefix(p string) string {
	p = strings.TrimPrefix(p, prefix)
	if p == "" {
		return "/"
	}
	return p
}
