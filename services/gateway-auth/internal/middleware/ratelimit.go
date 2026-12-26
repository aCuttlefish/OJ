package middleware

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"strconv"
	"sync"
	"sync/atomic"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/redis/go-redis/v9"

	"oj-microservices/gateway-auth/internal/response"
)

const rateLimitWindow = 60 * time.Second

// Atomic Redis Lua sliding-window limiter using a sorted set (no INCR/EXPIRE leak,
// no fixed-window 2x boundary burst).
var slidingWindowScript = redis.NewScript(`
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call("ZREMRANGEBYSCORE", key, "-inf", now - window)
local count = redis.call("ZCARD", key)
if count >= limit then
	return 0
end
redis.call("ZADD", key, now, member)
redis.call("PEXPIRE", key, window)
return 1
`)

// RateLimiter checks per-user per-route limits in a 60s sliding window.
type RateLimiter interface {
	Allow(ctx context.Context, userID int64, routeKey string, limit int) (bool, error)
}

// RedisRateLimiter implements a 60s sliding window in Redis (atomic Lua ZSET) with
// an in-memory sliding-window fallback when Redis is unavailable.
type RedisRateLimiter struct {
	rdb     *redis.Client
	nowFunc func() time.Time
	seq     atomic.Uint64

	mu       sync.Mutex
	fallback map[string][]time.Time
}

// NewRedisRateLimiter creates a Redis-backed limiter (rdb may be nil in pure unit tests).
func NewRedisRateLimiter(rdb *redis.Client) *RedisRateLimiter {
	return &RedisRateLimiter{
		rdb:      rdb,
		nowFunc:  time.Now,
		fallback: make(map[string][]time.Time),
	}
}

func (l *RedisRateLimiter) now() time.Time {
	if l.nowFunc != nil {
		return l.nowFunc()
	}
	return time.Now()
}

func (l *RedisRateLimiter) Allow(ctx context.Context, userID int64, routeKey string, limit int) (bool, error) {
	if limit <= 0 {
		return true, nil
	}
	key := fmt.Sprintf("oj:ratelimit:%d:%s", userID, routeKey)
	now := l.now()

	if l.rdb != nil {
		nowMs := now.UnixMilli()
		member := strconv.FormatInt(nowMs, 10) + "-" + strconv.FormatUint(l.seq.Add(1), 10)
		res, err := slidingWindowScript.Run(ctx, l.rdb, []string{key}, nowMs, rateLimitWindow.Milliseconds(), limit, member).Int64()
		if err == nil {
			return res == 1, nil
		}
		log.Printf("[ratelimit] redis fallback triggered for %s: %v", key, err)
	}

	return l.allowMemory(key, limit, now), nil
}

func (l *RedisRateLimiter) allowMemory(key string, limit int, now time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()

	cutoff := now.Add(-rateLimitWindow)
	entries := l.fallback[key]
	keep := entries[:0]
	for _, ts := range entries {
		if ts.After(cutoff) {
			keep = append(keep, ts)
		}
	}
	if len(keep) >= limit {
		l.fallback[key] = keep
		return false
	}
	keep = append(keep, now)
	l.fallback[key] = keep
	return true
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
