package handler

import (
	"context"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"

	"oj-microservices/gateway-auth/internal/repo"
)

// RedisPinger abstracts Redis connectivity checks for testing.
type RedisPinger interface {
	Ping(ctx context.Context) error
}

// HealthHandler serves GET /health as flat JSON (exempt from standard envelope).
type HealthHandler struct {
	users repo.UserRepository
	redis RedisPinger
}

// NewHealthHandler constructs a HealthHandler.
func NewHealthHandler(users repo.UserRepository, redis RedisPinger) *HealthHandler {
	return &HealthHandler{users: users, redis: redis}
}

// Health checks OpenGauss (core) and Redis (degradable).
func (h *HealthHandler) Health(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), 2*time.Second)
	defer cancel()

	ogStatus := "ok"
	if h.users == nil || h.users.Ping(ctx) != nil {
		ogStatus = "down"
	}

	redisStatus := "ok"
	if h.redis == nil || h.redis.Ping(ctx) != nil {
		redisStatus = "down"
	}

	overall := "ok"
	httpCode := http.StatusOK
	if ogStatus == "down" {
		overall = "down"
		httpCode = http.StatusServiceUnavailable
	} else if redisStatus == "down" {
		overall = "degraded"
	}

	c.JSON(httpCode, gin.H{
		"status":  overall,
		"service": "gateway-auth",
		"dependencies": gin.H{
			"opengauss": ogStatus,
			"redis":     redisStatus,
		},
	})
}
