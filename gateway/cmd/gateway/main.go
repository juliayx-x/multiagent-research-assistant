// Command gateway is the public entry point: it authenticates users, rate limits them and
// proxies /api/* to the internal agent service.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/redis/go-redis/v9"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/auth"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/config"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/proxy"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/ratelimit"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/server"
	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/store"
)

func main() {
	// the distroless image has no shell or curl, so its HEALTHCHECK runs the binary itself
	if len(os.Args) > 1 && os.Args[1] == "healthcheck" {
		os.Exit(healthcheck())
	}
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	if err := run(log); err != nil {
		log.Error("gateway stopped", "err", err)
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	cfg, err := config.Load(os.Getenv, log)
	if err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	users, err := store.Connect(ctx, cfg.DatabaseURL, cfg.Env == "dev")
	if err != nil {
		return err
	}
	defer users.Close()

	ropts, err := redis.ParseURL(cfg.RedisURL)
	if err != nil {
		return err
	}
	rdb := redis.NewClient(ropts)
	defer rdb.Close()

	agentProxy, err := proxy.New(cfg.AgentURL, cfg.MaxUploadBytes, log)
	if err != nil {
		return err
	}

	handler := server.New(server.Deps{
		Config:  cfg,
		Log:     log,
		Limiter: ratelimit.NewRedis(rdb),
		Proxy:   agentProxy,
		Auth: &auth.Handler{
			Users: users, Tokens: auth.NewTokens(cfg.JWTSecret, cfg.TokenTTL), Log: log,
			CookieName: cfg.CookieName, CookieSecure: cfg.CookieSecure,
		},
		Checks: []server.Check{
			server.AgentCheck(cfg.AgentURL, &http.Client{Timeout: 3 * time.Second}),
			{Name: "db", Fn: users.Ping},
			{Name: "redis", Fn: func(ctx context.Context) error { return rdb.Ping(ctx).Err() }},
		},
	})

	srv := &http.Server{
		Addr:    ":" + cfg.Port,
		Handler: handler,
		// Slow-header attacks are cut off, but there is deliberately NO WriteTimeout (and no
		// ReadTimeout): a write deadline would kill a long streamed answer, and uploads of
		// big files need time to arrive. Per-route limits live in the proxy instead.
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       120 * time.Second,
	}

	errc := make(chan error, 1)
	go func() {
		log.Info("gateway listening", "addr", srv.Addr, "agent", cfg.AgentURL, "env", cfg.Env)
		errc <- srv.ListenAndServe()
	}()

	select {
	case err := <-errc:
		return err
	case <-ctx.Done():
	}

	log.Info("shutting down")
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil && !errors.Is(err, context.DeadlineExceeded) {
		return err
	}
	// streams still open after the grace period are cut
	_ = srv.Close()
	return nil
}

// healthcheck asks the local gateway for /healthz; exit code 0 means healthy.
func healthcheck() int {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	client := &http.Client{Timeout: 3 * time.Second}
	res, err := client.Get("http://127.0.0.1:" + port + "/healthz")
	if err != nil {
		return 1
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return 1
	}
	return 0
}
