package repo

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/lib/pq"
	"golang.org/x/crypto/bcrypt"
)

var (
	ErrUserExists   = errors.New("username already exists")
	ErrUserNotFound = errors.New("user not found")
)

const SeedSentinel = "__SEED_ON_BOOT__"

// User represents a row in the OpenGauss users table.
type User struct {
	ID           int64     `json:"id"`
	Username     string    `json:"username"`
	PasswordHash string    `json:"-"`
	Role         string    `json:"role"`
	CreatedAt    time.Time `json:"created_at,omitempty"`
}

// UserRepository abstracts persistence for unit tests and OpenGauss.
type UserRepository interface {
	SeedBootUsers(ctx context.Context) error
	CreateUser(ctx context.Context, username, passwordHash, role string) (*User, error)
	GetByUsername(ctx context.Context, username string) (*User, error)
	GetByID(ctx context.Context, id int64) (*User, error)
	Ping(ctx context.Context) error
}

// OpenGaussUserRepo implements UserRepository over database/sql (compatible with lib/pq & openGauss-connector-go-pq).
type OpenGaussUserRepo struct {
	db *sql.DB
}

// OpenDB establishes a connection pool to OpenGauss.
func OpenDB(host string, port int, dbName, user, password string) (*sql.DB, error) {
	dsn := fmt.Sprintf("host=%s port=%d user=%s password=%s dbname=%s sslmode=disable connect_timeout=5",
		host, port, user, password, dbName)
	db, err := sql.Open("postgres", dsn)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(20)
	db.SetMaxIdleConns(5)
	db.SetConnMaxLifetime(30 * time.Minute)
	return db, nil
}

// NewOpenGaussUserRepo wraps an initialized *sql.DB.
func NewOpenGaussUserRepo(db *sql.DB) *OpenGaussUserRepo {
	return &OpenGaussUserRepo{db: db}
}

// SeedBootUsers idempotently replaces '__SEED_ON_BOOT__' rows with valid bcrypt($2a$10$) hashes.
func (r *OpenGaussUserRepo) SeedBootUsers(ctx context.Context) error {
	seeds := []struct {
		id       int64
		username string
		plain    string
		role     string
	}{
		{1, "admin", "Admin@2026", "admin"},
		{2, "student1", "Student@2026", "user"},
	}

	for _, s := range seeds {
		hashBytes, err := bcrypt.GenerateFromPassword([]byte(s.plain), 10)
		if err != nil {
			return err
		}
		hash := string(hashBytes)

		res, err := r.db.ExecContext(ctx,
			`UPDATE users SET password_hash = $1 WHERE username = $2 AND password_hash = $3`,
			hash, s.username, SeedSentinel,
		)
		if err != nil {
			return err
		}
		affected, _ := res.RowsAffected()
		if affected == 0 {
			// Ensure seeded rows exist even if DB started without SQL seed rows.
			_, err = r.db.ExecContext(ctx,
				`INSERT INTO users (id, username, password_hash, role) VALUES ($1, $2, $3, $4) ON DUPLICATE KEY UPDATE NOTHING`,
				s.id, s.username, hash, s.role,
			)
			if err != nil {
				return err
			}
		}
	}
	_, _ = r.db.ExecContext(ctx, `SELECT setval('users_id_seq', COALESCE((SELECT MAX(id) FROM users), 1), true)`)
	return nil
}

// CreateUser inserts a new user using RETURNING id (never LastInsertId).
func (r *OpenGaussUserRepo) CreateUser(ctx context.Context, username, passwordHash, role string) (*User, error) {
	u := &User{
		Username:     username,
		PasswordHash: passwordHash,
		Role:         role,
	}
	err := r.db.QueryRowContext(ctx,
		`INSERT INTO users (username, password_hash, role) VALUES ($1, $2, $3) RETURNING id, created_at`,
		username, passwordHash, role,
	).Scan(&u.ID, &u.CreatedAt)
	if err != nil {
		var pqErr *pq.Error
		if errors.As(err, &pqErr) && pqErr.Code == "23505" {
			return nil, ErrUserExists
		}
		if strings.Contains(strings.ToLower(err.Error()), "duplicate") || strings.Contains(strings.ToLower(err.Error()), "unique") {
			return nil, ErrUserExists
		}
		return nil, err
	}
	return u, nil
}

// GetByUsername loads a user by exact username.
func (r *OpenGaussUserRepo) GetByUsername(ctx context.Context, username string) (*User, error) {
	u := &User{}
	err := r.db.QueryRowContext(ctx,
		`SELECT id, username, password_hash, role, created_at FROM users WHERE username = $1`,
		username,
	).Scan(&u.ID, &u.Username, &u.PasswordHash, &u.Role, &u.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, ErrUserNotFound
	}
	if err != nil {
		return nil, err
	}
	return u, nil
}

// GetByID loads a user by primary key.
func (r *OpenGaussUserRepo) GetByID(ctx context.Context, id int64) (*User, error) {
	u := &User{}
	err := r.db.QueryRowContext(ctx,
		`SELECT id, username, password_hash, role, created_at FROM users WHERE id = $1`,
		id,
	).Scan(&u.ID, &u.Username, &u.PasswordHash, &u.Role, &u.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, ErrUserNotFound
	}
	if err != nil {
		return nil, err
	}
	return u, nil
}

// Ping verifies database connectivity.
func (r *OpenGaussUserRepo) Ping(ctx context.Context) error {
	return r.db.PingContext(ctx)
}
