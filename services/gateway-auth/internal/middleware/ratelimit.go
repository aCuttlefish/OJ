package middleware

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"sync"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/redis/go-redis/v9"

	"oj-microservices/gateway-auth/internal/response"
)

// RateLimiter checks per-user per-route limits in a 60s window.
type RateLimiter interface {
	Allow(ctx context.Context, userID int64, routeKey string, limit int) (bool, error)
}

// RedisRateLimiter implements a 60s fixed counting window in Redis with in-memory fallback.
type RedisRateLimiter struct {
	rdb *redis.Client

	mu       sync.Mutex
	fallback map[string]memWindow
}

type memWindow struct {
	count   int
	resetAt time.Time
}

// NewRedisRateLimiter creates a Redis-backed limiter (rdb may be nil in pure unit tests).
func NewRedisRateLimiter(rdb *redis.Client) *RedisRateLimiter {
	return &RedisRateLimiter{
		rdb:      rdb,
		fallback: make(map[string]memWindow),
	}
}

func (l *RedisRateLimiter) Allow(ctx context.Context, userID int64, routeKey string, limit int) (bool, error) {
	if limit <= 0 {
		return true, nil
	}
	key := fmt.Sprintf("oj:ratelimit:%d:%s", userID, routeKey)

	if l.rdb != nil {
		count, err := l.rdb.Incr(ctx, key).Result()
		if err == nil {
			if count == 1 {
				_ = l.rdb.Expire(ctx, key, 60*time.Second).Err()
			}
			return count <= int64(limit), nil
		}
		log.Printf("[ratelimit] redis fallback triggered for %s: %v", key, err)
	}

	return l.allowMemory(key, limit), nil
}

func (l *RedisRateLimiter) allowMemory(key string, limit int) bool {
	l.mu.Lock()
	defer l.mu.Unlock()

	now := time.Now()
	w, ok := l.fallback[key]
	if !ok || now.After(w.resetAt) {
		l.fallback[key] = memWindow{count: 1, resetAt: now.Add(60 * time.Second)}
		return true
	}
	w.count++
	l.fallback[key] = w
	return w.count <= limit
}

// RateLimit enforces per-user rate limits on POST /submissions and POST /ai/diagnose.
func RateLimit(limiter RateLimiter, routeKey string, limit int) gin.HandlerFunc {
	return func(c *gin.Context) {
		uidVal, ok := c.Get("user_id")
		if !ok {
			c.Next()
			return
		}
		uid, ok := uidVal.(int64)
		if !ok || uid <= 0 {
			c.Next()
			return
		}

		allowed, err := limiter.Allow(c.Request.Context(), uid, routeKey, limit)
		if err != nil {
			// Graceful degradation if limiter fails unexpectedly.
			log.Printf("[ratelimit] unexpected error: %v", err)
			c.Next()
			return
		}
		if !allowed {
			response.Error(c, http.StatusTooManyRequests, response.CodeRateLimited, "rate limit exceeded, please try again later")
			return
		}
		c.Next()
	}
}
