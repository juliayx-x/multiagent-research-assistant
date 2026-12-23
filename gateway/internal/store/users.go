// Package store is the gateway's postgres access (users only; everything else belongs to the agent).
package store

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/juliaxu/multiagent-research-assistant/gateway/internal/auth"
)

// placeholderHash is what the python side writes when it creates a user without a password
// (rag/store.py get_or_create_user). It is not a valid bcrypt hash, so nobody can log in
// with it. In dev, registering that email claims the row; outside dev that would let anyone
// take over such an account, so it is reported as ErrExists instead.
const placeholderHash = "no-login-in-phase-1"

type Users struct {
	pool       *pgxpool.Pool
	allowClaim bool // only true when GATEWAY_ENV=dev
}

func Connect(ctx context.Context, url string, allowClaim bool) (*Users, error) {
	pool, err := pgxpool.New(ctx, url) // connects lazily, so the gateway can start before postgres
	if err != nil {
		return nil, err
	}
	return &Users{pool: pool, allowClaim: allowClaim}, nil
}

func (u *Users) Close() { u.pool.Close() }

func (u *Users) Ping(ctx context.Context) error { return u.pool.Ping(ctx) }

// Create inserts a new user, or takes over a row that only has the placeholder hash
// (a user the python side created before logins existed, with their documents intact).
// A row with a real hash is left alone and reported as ErrExists. One statement, so two
// concurrent registrations for the same email cannot both win.
func (u *Users) Create(ctx context.Context, email, hash string) (auth.User, error) {
	var id string
	var claimable *string // NULL never matches, so outside dev no existing row is taken over
	if u.allowClaim {
		h := placeholderHash
		claimable = &h
	}
	err := u.pool.QueryRow(ctx, `
		INSERT INTO users (email, password_hash) VALUES ($1, $2)
		ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash
		WHERE users.password_hash = $3
		RETURNING id::text`, email, hash, claimable).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return auth.User{}, auth.ErrExists
	}
	if err != nil {
		return auth.User{}, err
	}
	return auth.User{ID: id, Email: email, PasswordHash: hash}, nil
}

func (u *Users) ByEmail(ctx context.Context, email string) (auth.User, error) {
	var usr auth.User
	err := u.pool.QueryRow(ctx,
		`SELECT id::text, email, password_hash FROM users WHERE email = $1`, email).
		Scan(&usr.ID, &usr.Email, &usr.PasswordHash)
	if errors.Is(err, pgx.ErrNoRows) {
		return auth.User{}, auth.ErrNotFound
	}
	return usr, err
}
