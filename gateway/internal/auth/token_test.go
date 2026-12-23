package auth

import (
	"strings"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

var secret = []byte("0123456789abcdef0123456789abcdef")

func TestIssueAndVerify(t *testing.T) {
	tk := NewTokens(secret, time.Hour)
	raw, _, err := tk.Issue("user-1", "a@b.c")
	if err != nil {
		t.Fatal(err)
	}
	c, err := tk.Verify(raw)
	if err != nil || c.Subject != "user-1" || c.Email != "a@b.c" {
		t.Fatalf("got %+v %v", c, err)
	}
}

func TestExpiredRejected(t *testing.T) {
	tk := NewTokens(secret, time.Hour)
	raw, _, _ := tk.Issue("u", "a@b.c")
	tk.now = func() time.Time { return time.Now().Add(2 * time.Hour) }
	if _, err := tk.Verify(raw); err == nil {
		t.Fatal("expired token accepted")
	}
}

func TestTamperedRejected(t *testing.T) {
	tk := NewTokens(secret, time.Hour)
	raw, _, _ := tk.Issue("u", "a@b.c")
	parts := strings.Split(raw, ".")
	parts[2] = parts[2][:len(parts[2])-2] + "xx"
	if _, err := tk.Verify(strings.Join(parts, ".")); err == nil {
		t.Fatal("tampered signature accepted")
	}
	other := NewTokens([]byte("another-secret-another-secret-12"), time.Hour)
	if _, err := other.Verify(raw); err == nil {
		t.Fatal("token from another secret accepted")
	}
}

func TestNoneAlgorithmRejected(t *testing.T) {
	tk := NewTokens(secret, time.Hour)
	raw, err := jwt.NewWithClaims(jwt.SigningMethodNone, Claims{
		Email: "a@b.c",
		RegisteredClaims: jwt.RegisteredClaims{
			Subject: "u", ExpiresAt: jwt.NewNumericDate(time.Now().Add(time.Hour)),
		},
	}).SignedString(jwt.UnsafeAllowNoneSignatureType)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := tk.Verify(raw); err == nil {
		t.Fatal("alg none accepted")
	}
}

func TestGarbageRejected(t *testing.T) {
	if _, err := NewTokens(secret, time.Hour).Verify("not-a-jwt"); err == nil {
		t.Fatal("garbage accepted")
	}
}
