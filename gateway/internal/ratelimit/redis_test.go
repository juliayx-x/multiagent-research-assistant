package ratelimit

import (
	"context"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/redis/go-redis/v9"
)

func TestRedisFixedWindow(t *testing.T) {
	mr := miniredis.RunT(t)
	l := NewRedis(redis.NewClient(&redis.Options{Addr: mr.Addr()}))
	ctx := context.Background()

	for i := 0; i < 3; i++ {
		res, err := l.Allow(ctx, "k", 3, time.Minute)
		if err != nil || !res.Allowed {
			t.Fatalf("request %d: %v %+v", i, err, res)
		}
	}
	res, err := l.Allow(ctx, "k", 3, time.Minute)
	if err != nil || res.Allowed || res.RetryAfter <= 0 || res.RetryAfter > time.Minute {
		t.Fatalf("4th request should be blocked: %v %+v", err, res)
	}
	if other, _ := l.Allow(ctx, "other", 3, time.Minute); !other.Allowed {
		t.Fatal("keys share a counter")
	}

	mr.FastForward(time.Minute + time.Second)
	if res, _ := l.Allow(ctx, "k", 3, time.Minute); !res.Allowed {
		t.Fatal("window did not reset")
	}
}

func TestRedisDownReturnsError(t *testing.T) {
	mr := miniredis.RunT(t)
	l := NewRedis(redis.NewClient(&redis.Options{Addr: mr.Addr(), MaxRetries: -1}))
	mr.Close()
	if _, err := l.Allow(context.Background(), "k", 1, time.Minute); err == nil {
		t.Fatal("expected an error")
	}
}
