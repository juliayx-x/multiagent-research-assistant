// Package httpx holds small helpers shared by handlers and middleware.
package httpx

import (
	"context"
	"encoding/json"
	"net/http"
)

type ctxKey int

const (
	requestIDKey ctxKey = iota
	metaKey
)

// Meta is filled in by later middleware (auth) so the logging middleware,
// which wraps everything, can report the user without parsing tokens itself.
type Meta struct{ UserID string }

func WithRequestID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, requestIDKey, id)
}

func RequestID(ctx context.Context) string {
	id, _ := ctx.Value(requestIDKey).(string)
	return id
}

func WithMeta(ctx context.Context, m *Meta) context.Context {
	return context.WithValue(ctx, metaKey, m)
}

// MetaFrom returns the request's Meta, or a throwaway one if there is none.
func MetaFrom(ctx context.Context) *Meta {
	if m, ok := ctx.Value(metaKey).(*Meta); ok {
		return m
	}
	return &Meta{}
}

func JSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

// Error writes {"detail": msg}, the same shape the agent uses, so the web app has one error format.
func Error(w http.ResponseWriter, status int, msg string) {
	JSON(w, status, map[string]string{"detail": msg})
}
