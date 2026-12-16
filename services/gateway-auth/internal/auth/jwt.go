package auth

import (
	"errors"
	"fmt"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

// CustomClaims matches the frozen JWT payload: sub (int64), username, role, exp.
type CustomClaims struct {
	Sub      int64  `json:"sub"`
	Username string `json:"username"`
	Role     string `json:"role"`
	Exp      int64  `json:"exp"`
}

func (c CustomClaims) GetExpirationTime() (*jwt.NumericDate, error) {
	return jwt.NewNumericDate(time.Unix(c.Exp, 0)), nil
}

func (c CustomClaims) GetIssuedAt() (*jwt.NumericDate, error) { return nil, nil }
func (c CustomClaims) GetNotBefore() (*jwt.NumericDate, error) { return nil, nil }
func (c CustomClaims) GetIssuer() (string, error)              { return "", nil }
func (c CustomClaims) GetSubject() (string, error) {
	return fmt.Sprintf("%d", c.Sub), nil
}
func (c CustomClaims) GetAudience() (jwt.ClaimStrings, error) { return nil, nil }

// Manager signs and validates HS256 JWT tokens.
type Manager struct {
	secret      []byte
	expireHours int
}

// NewManager constructs a JWT Manager.
func NewManager(secret string, expireHours int) *Manager {
	if expireHours <= 0 {
		expireHours = 24
	}
	return &Manager{
		secret:      []byte(secret),
		expireHours: expireHours,
	}
}

// Generate signs a new JWT for the given user.
func (m *Manager) Generate(userID int64, username, role string) (string, error) {
	claims := CustomClaims{
		Sub:      userID,
		Username: username,
		Role:     role,
		Exp:      time.Now().Add(time.Duration(m.expireHours) * time.Hour).Unix(),
	}
	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	return token.SignedString(m.secret)
}

// Verify parses and validates an HS256 JWT token string.
func (m *Manager) Verify(tokenString string) (*CustomClaims, error) {
	claims := &CustomClaims{}
	token, err := jwt.ParseWithClaims(
		tokenString,
		claims,
		func(t *jwt.Token) (interface{}, error) {
			if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok || t.Method.Alg() != jwt.SigningMethodHS256.Alg() {
				return nil, fmt.Errorf("unexpected signing method: %v", t.Header["alg"])
			}
			return m.secret, nil
		},
		jwt.WithValidMethods([]string{jwt.SigningMethodHS256.Alg()}),
	)
	if err != nil {
		return nil, err
	}
	if !token.Valid || claims.Sub <= 0 || claims.Username == "" {
		return nil, errors.New("invalid token claims")
	}
	return claims, nil
}
