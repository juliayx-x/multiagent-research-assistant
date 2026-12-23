package server

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/httpx"
)

// Check is one dependency probe for /readyz.
type Check struct {
	Name string
	Fn   func(context.Context) error
}

// Healthz only says the gateway process is up (liveness). It touches no dependency, so a
// postgres outage does not make an orchestrator restart a perfectly good gateway.
func Healthz(w http.ResponseWriter, r *http.Request) {
	httpx.JSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

// Readyz runs every check (readiness): 200 when all pass, 503 with the failing ones otherwise.
func Readyz(checks []Check) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		results := map[string]string{}
		ready := true
		for _, c := range checks {
			if err := c.Fn(ctx); err != nil {
				results[c.Name] = "down"
				ready = false
			} else {
				results[c.Name] = "ok"
			}
		}
		status, word := http.StatusOK, "ready"
		if !ready {
			status, word = http.StatusServiceUnavailable, "not ready"
		}
		httpx.JSON(w, status, map[string]any{"status": word, "checks": results})
	}
}

// AgentCheck calls the agent's GET /health and wants HTTP 200 with status "ok".
func AgentCheck(agentURL string, client *http.Client) Check {
	return Check{Name: "agent", Fn: func(ctx context.Context) error {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, agentURL+"/health", nil)
		if err != nil {
			return err
		}
		res, err := client.Do(req)
		if err != nil {
			return err
		}
		defer res.Body.Close()
		var body struct {
			Status string `json:"status"`
		}
		_ = json.NewDecoder(res.Body).Decode(&body)
		if res.StatusCode != http.StatusOK || body.Status != "ok" {
			return fmt.Errorf("agent health: http %d status %q", res.StatusCode, body.Status)
		}
		return nil
	}}
}
