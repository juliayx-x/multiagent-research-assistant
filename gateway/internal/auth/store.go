package auth

import (
	"context"
	"errors"
)

type User struct {
	ID           string
	Email        string
	PasswordHash string
}

var (
	ErrExists   = errors.New("email already registered")
	ErrNotFound = errors.New("user not found")
)

// UserStore is the part of the database the auth handlers need. Tests use a fake.
type UserStore interface {
	// Create inserts a user. It returns ErrExists when the email is taken by a real account.
	Create(ctx context.Context, email, passwordHash string) (User, error)
	ByEmail(ctx context.Context, email string) (User, error)
	Ping(ctx context.Context) error
}
