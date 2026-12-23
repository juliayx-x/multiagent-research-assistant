// Package ratelimit limits requests per key with a fixed window counter kept in redis,
// so every gateway instance shares the same counts.
package ratelimit

import (
	"context"
	"time"

	"github.com/redis/go-redis/v9"
)

type Result struct {
	Allowed    bool
	RetryAfter time.Duration
}

// Limiter says whether one more request for key fits in `limit` per `window`.
type Limiter interface {
	Allow(ctx context.Context, key string, limit int, window time.Duration) (Result, error)
}

// INCR and the first EXPIRE run as one script so a crash between them can never leave a
// counter without a ttl (which would block that key forever).
var script = redis.NewScript(`
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('PEXPIRE', KEYS[1], ARGV[1]) end
return {n, redis.call('PTTL', KEYS[1])}
`)

type Redis struct{ client redis.Scripter }

func NewRedis(c redis.Scripter) *Redis { return &Redis{client: c} }

func (r *Redis) Allow(ctx context.Context, key string, limit int, window time.Duration) (Result, error) {
	out, err := script.Run(ctx, r.client, []string{"rl:" + key}, window.Milliseconds()).Int64Slice()
	if err != nil {
		return Result{}, err
	}
	if out[0] <= int64(limit) {
		return Result{Allowed: true}, nil
	}
	ttl := time.Duration(out[1]) * time.Millisecond
	if ttl <= 0 {
		ttl = window
	}
	return Result{RetryAfter: ttl}, nil
}
