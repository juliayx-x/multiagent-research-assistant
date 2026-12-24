// Package config reads the gateway settings from environment variables.
package config

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"strconv"
	"strings"
	"time"
)

type Config struct {
	Port         string
	AgentURL     string
	DatabaseURL  string
	RedisURL     string
	JWTSecret    []byte
	Env          string // "dev" or "prod"
	CookieName   string
	CookieSecure bool
	TokenTTL     time.Duration

	MaxUploadBytes int64

	QueryLimit    int // per user per minute on /api/query
	UploadLimit   int // per user per minute on POST /api/documents
	LoginLimit    int // per ip per minute on /auth/login
	RegisterLimit int // per ip per minute on /auth/register

	TrustProxy bool // read the client ip from X-Forwarded-For
}

// Load reads the environment. getenv is injected so tests need no real environment.
func Load(getenv func(string) string, log *slog.Logger) (Config, error) {
	str := func(key, def string) string {
		if v := strings.TrimSpace(getenv(key)); v != "" {
			return v
		}
		return def
	}
	num := func(key string, def int) (int, error) {
		v := strings.TrimSpace(getenv(key))
		if v == "" {
			return def, nil
		}
		n, err := strconv.Atoi(v)
		if err != nil || n < 0 {
			return 0, fmt.Errorf("%s must be a non-negative integer", key)
		}
		return n, nil
	}

	c := Config{
		Port:        str("PORT", "8080"),
		AgentURL:    strings.TrimRight(str("AGENT_URL", "http://localhost:8000"), "/"),
		DatabaseURL: str("DATABASE_URL", "postgresql://rag:rag_local_pw@localhost:5432/rag"),
		RedisURL:    str("REDIS_URL", "redis://localhost:6379/0"),
		Env:         strings.ToLower(str("GATEWAY_ENV", "dev")),
		CookieName:  str("COOKIE_NAME", "rag_session"),
		TokenTTL:    24 * time.Hour,
		TrustProxy:  str("TRUST_PROXY", "false") == "true",
	}
	// in prod the session cookie is Secure unless COOKIE_SECURE=false says otherwise
	c.CookieSecure = str("COOKIE_SECURE", strconv.FormatBool(c.Env == "prod")) == "true"

	mb, err := num("MAX_UPLOAD_MB", 25)
	if err != nil {
		return c, err
	}
	c.MaxUploadBytes = int64(mb) << 20

	if c.QueryLimit, err = num("RATE_QUERY_PER_MIN", 20); err != nil {
		return c, err
	}
	if c.UploadLimit, err = num("RATE_UPLOAD_PER_MIN", 10); err != nil {
		return c, err
	}
	if c.LoginLimit, err = num("RATE_LOGIN_PER_MIN", 10); err != nil {
		return c, err
	}
	if c.RegisterLimit, err = num("RATE_REGISTER_PER_MIN", 10); err != nil {
		return c, err
	}

	secret := strings.TrimSpace(getenv("JWT_SECRET"))
	switch {
	case secret != "":
		if len(secret) < 32 {
			return c, errors.New("JWT_SECRET must be at least 32 characters")
		}
		c.JWTSecret = []byte(secret)
	case c.Env == "dev":
		b := make([]byte, 32)
		if _, err := rand.Read(b); err != nil {
			return c, err
		}
		c.JWTSecret = []byte(hex.EncodeToString(b))
		log.Warn("JWT_SECRET not set: using a random one, sessions end when the gateway restarts")
	default:
		return c, errors.New("JWT_SECRET is required unless GATEWAY_ENV=dev")
	}
	return c, nil
}
