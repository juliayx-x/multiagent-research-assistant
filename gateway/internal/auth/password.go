package auth

import (
	"errors"
	"net/mail"
	"strings"

	"golang.org/x/crypto/bcrypt"
)

const (
	MinPasswordLen = 8
	maxPasswordLen = 72 // bcrypt only reads the first 72 bytes
)

var (
	ErrWeakPassword = errors.New("password must be 8 to 72 bytes")
	ErrBadEmail     = errors.New("enter a valid email address")
)

// dummyHash is compared against when the email is unknown, so a failed login for a
// missing user costs about the same time as one for a wrong password.
var dummyHash, _ = bcrypt.GenerateFromPassword([]byte("dummy-password-for-timing"), bcrypt.DefaultCost)

func HashPassword(pw string) (string, error) {
	if len(pw) < MinPasswordLen || len(pw) > maxPasswordLen {
		return "", ErrWeakPassword
	}
	h, err := bcrypt.GenerateFromPassword([]byte(pw), bcrypt.DefaultCost)
	return string(h), err
}

func CheckPassword(hash, pw string) bool {
	return bcrypt.CompareHashAndPassword([]byte(hash), []byte(pw)) == nil
}

// NormalizeEmail lowercases and validates. Domains without a dot are allowed on purpose:
// the dev user is dev@local.
func NormalizeEmail(raw string) (string, error) {
	email := strings.ToLower(strings.TrimSpace(raw))
	addr, err := mail.ParseAddress(email)
	if err != nil || addr.Address != email || len(email) > 254 {
		return "", ErrBadEmail
	}
	return email, nil
}
