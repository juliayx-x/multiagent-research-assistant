package proxy

import (
	"bufio"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/auth"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/httpx"
)

var quiet = slog.New(slog.NewTextHandler(io.Discard, nil))

// gateway puts the proxy behind a stand-in for the auth middleware.
func gateway(t *testing.T, upstream http.Handler, maxBody int64) *httptest.Server {
	t.Helper()
	up := httptest.NewServer(upstream)
	t.Cleanup(up.Close)
	p, err := New(up.URL, maxBody, quiet)
	if err != nil {
		t.Fatal(err)
	}
	mux := http.NewServeMux()
	mux.Handle("/api/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ctx := httpx.WithRequestID(r.Context(), "req-1")
		if r.Header.Get("X-Test-User") != "" {
			ctx = auth.WithUser(ctx, auth.User{ID: "u1", Email: r.Header.Get("X-Test-User")})
		}
		p.ServeHTTP(w, r.WithContext(ctx))
	}))
	gw := httptest.NewServer(mux)
	t.Cleanup(gw.Close)
	return gw
}

func get(t *testing.T, url string, hdr map[string]string) *http.Response {
	t.Helper()
	req, _ := http.NewRequest("GET", url, nil)
	for k, v := range hdr {
		req.Header.Set(k, v)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { res.Body.Close() })
	return res
}

func TestStripsPrefixAndReplacesSpoofedHeaders(t *testing.T) {
	gw := gateway(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, r.URL.Path+"|"+r.URL.RawQuery+"|"+r.Header.Get("X-User-Email")+"|"+
			r.Header.Get("X-Request-Id")+"|"+r.Header.Get("Cookie")+"|"+r.Header.Get("Authorization"))
	}), 1<<20)

	res := get(t, gw.URL+"/api/documents?x=1", map[string]string{
		"X-Test-User":   "real@user",
		"X-User-Email":  "someone@else",
		"Cookie":        "rag_session=secret",
		"Authorization": "Bearer secret",
	})
	body, _ := io.ReadAll(res.Body)
	if string(body) != "/documents|x=1|real@user|req-1||" {
		t.Fatalf("upstream saw %q", body)
	}
}

func TestSpoofedHeaderNeverReachesAgentWithoutUser(t *testing.T) {
	gw := gateway(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, "["+r.Header.Get("X-User-Email")+"]")
	}), 1<<20)
	res := get(t, gw.URL+"/api/documents", map[string]string{"X-User-Email": "someone@else"})
	body, _ := io.ReadAll(res.Body)
	if string(body) != "[]" {
		t.Fatalf("spoofed header leaked: %q", body)
	}
}

func TestSSEStreamsIncrementally(t *testing.T) {
	release := make(chan struct{})
	gw := gateway(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		fl := w.(http.Flusher)
		io.WriteString(w, "event: sources\ndata: {}\n\n")
		fl.Flush()
		<-release // the second event is only sent after the test saw the first
		io.WriteString(w, "event: token\ndata: {\"text\":\"hi\"}\n\n")
		fl.Flush()
		io.WriteString(w, "event: done\ndata: {}\n\n")
		fl.Flush()
	}), 1<<20)

	res := get(t, gw.URL+"/api/query", map[string]string{"X-Test-User": "a@b", "Accept-Encoding": "gzip"})
	if ct := res.Header.Get("Content-Type"); ct != "text/event-stream" || res.Header.Get("Content-Encoding") != "" {
		t.Fatalf("headers changed: %q %q", ct, res.Header.Get("Content-Encoding"))
	}
	r := bufio.NewReader(res.Body)
	readEvent := func() string {
		line, err := r.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		return strings.TrimSpace(line)
	}

	got := make(chan string, 1)
	go func() { got <- readEvent() }()
	select {
	case first := <-got:
		if first != "event: sources" {
			t.Fatalf("first line %q", first)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("first event was buffered by the proxy")
	}
	close(release)
	r.ReadString('\n') // data line
	r.ReadString('\n') // blank
	if readEvent() != "event: token" {
		t.Fatal("second event missing")
	}
}

func TestClientDisconnectCancelsUpstream(t *testing.T) {
	cancelled := make(chan struct{})
	started := make(chan struct{})
	gw := gateway(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		io.WriteString(w, "event: sources\ndata: {}\n\n")
		w.(http.Flusher).Flush()
		close(started)
		<-r.Context().Done()
		close(cancelled)
	}), 1<<20)

	ctx, cancel := context.WithCancel(context.Background())
	req, _ := http.NewRequestWithContext(ctx, "GET", gw.URL+"/api/query", nil)
	req.Header.Set("X-Test-User", "a@b")
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	<-started
	cancel()
	res.Body.Close()
	select {
	case <-cancelled:
	case <-time.After(3 * time.Second):
		t.Fatal("upstream request was not cancelled")
	}
}

func TestUploadTooLarge(t *testing.T) {
	hit := false
	gw := gateway(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { hit = true }), 100)

	// declared length over the limit: refused without contacting the agent
	req, _ := http.NewRequest("POST", gw.URL+"/api/documents", strings.NewReader(strings.Repeat("x", 500)))
	req.Header.Set("X-Test-User", "a@b")
	res, err := http.DefaultClient.Do(req)
	if err != nil || res.StatusCode != 413 || hit {
		t.Fatalf("known length: %v %v hit=%v", err, res, hit)
	}

	// unknown length (chunked): cut off while streaming
	pr, pw := io.Pipe()
	go func() { pw.Write([]byte(strings.Repeat("x", 500))); pw.Close() }()
	req, _ = http.NewRequest("POST", gw.URL+"/api/documents", pr)
	req.Header.Set("X-Test-User", "a@b")
	res, err = http.DefaultClient.Do(req)
	if err != nil || res.StatusCode != 413 {
		t.Fatalf("chunked: %v %v", err, res)
	}
}

func TestAgentDownIs502(t *testing.T) {
	up := httptest.NewServer(http.NotFoundHandler())
	url := up.URL
	up.Close()
	p, _ := New(url, 1<<20, quiet)
	rec := httptest.NewRecorder()
	p.ServeHTTP(rec, httptest.NewRequest("GET", "/api/documents", nil))
	if rec.Code != 502 {
		t.Fatalf("got %d", rec.Code)
	}
}
