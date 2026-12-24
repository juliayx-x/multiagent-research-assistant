package config

import (
	"io"
	"log/slog"
	"strings"
	"testing"
)

func env(m map[string]string) func(string) string { return func(k string) string { return m[k] } }

var quiet = slog.New(slog.NewTextHandler(io.Discard, nil))

func TestDefaultsInDevGenerateSecret(t *testing.T) {
	c, err := Load(env(nil), quiet)
	if err != nil {
		t.Fatal(err)
	}
	if c.Port != "8080" || c.AgentURL != "http://localhost:8000" || len(c.JWTSecret) < 32 {
		t.Fatalf("unexpected defaults: %+v", c)
	}
	if c.MaxUploadBytes != 25<<20 || c.QueryLimit != 20 || c.UploadLimit != 10 || c.LoginLimit != 10 {
		t.Fatalf("unexpected limits: %+v", c)
	}
}

func TestProdRequiresSecret(t *testing.T) {
	if _, err := Load(env(map[string]string{"GATEWAY_ENV": "prod"}), quiet); err == nil {
		t.Fatal("expected an error without JWT_SECRET")
	}
	long := strings.Repeat("x", 32)
	c, err := Load(env(map[string]string{"GATEWAY_ENV": "prod", "JWT_SECRET": long}), quiet)
	if err != nil || string(c.JWTSecret) != long {
		t.Fatalf("got %v %v", c, err)
	}
}

func TestShortSecretAndBadNumberRejected(t *testing.T) {
	if _, err := Load(env(map[string]string{"JWT_SECRET": "short"}), quiet); err == nil {
		t.Fatal("short secret accepted")
	}
	if _, err := Load(env(map[string]string{"MAX_UPLOAD_MB": "abc"}), quiet); err == nil {
		t.Fatal("bad number accepted")
	}
}

func TestCookieSecureDefaultsFollowEnv(t *testing.T) {
	secret := strings.Repeat("s", 32)
	prod, err := Load(env(map[string]string{"GATEWAY_ENV": "prod", "JWT_SECRET": secret}), quiet)
	if err != nil || !prod.CookieSecure {
		t.Fatalf("prod should default to a Secure cookie: %v %+v", err, prod)
	}
	off, _ := Load(env(map[string]string{"GATEWAY_ENV": "prod", "JWT_SECRET": secret, "COOKIE_SECURE": "false"}), quiet)
	if off.CookieSecure {
		t.Fatal("COOKIE_SECURE=false should win")
	}
	if dev, _ := Load(env(nil), quiet); dev.CookieSecure {
		t.Fatal("dev should not default to Secure")
	}
}
