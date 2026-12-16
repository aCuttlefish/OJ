package middleware

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/gin-gonic/gin"

	"oj-microservices/gateway-auth/internal/auth"
	"oj-microservices/gateway-auth/internal/response"
)

// HeaderSanitizer strips spoofed identity/internal headers from ALL incoming requests.
func HeaderSanitizer() gin.HandlerFunc {
	return func(c *gin.Context) {
		c.Request.Header.Del("X-User-Id")
		c.Request.Header.Del("X-Username")
		c.Request.Header.Del("X-User-Role")
		c.Request.Header.Del("X-Internal-Token")
		c.Next()
	}
}

// BlockInternal rejects any public call targeting /internal or /internal/*.
func BlockInternal() gin.HandlerFunc {
	return func(c *gin.Context) {
		p := c.Request.URL.Path
		if p == "/internal" || strings.HasPrefix(p, "/internal/") {
			response.Error(c, http.StatusForbidden, response.CodeForbidden, "internal endpoints are not exposed publicly")
			return
		}
		c.Next()
	}
}

// isPublicRoute checks strict Method + Path matches for unauthenticated endpoints.
func isPublicRoute(method, path string) bool {
	if method == http.MethodGet {
		if path == "/health" || path == "/metrics" || path == "/api/v1/problems" {
			return true
		}
		if strings.HasPrefix(path, "/api/v1/problems/") {
			rest := strings.TrimPrefix(path, "/api/v1/problems/")
			if rest != "" && !strings.Contains(rest, "/") {
				return true
			}
		}
		return false
	}
	if method == http.MethodPost {
		return path == "/api/v1/auth/register" || path == "/api/v1/auth/login"
	}
	return false
}

// JWTAuth validates Bearer JWT on all non-public routes and injects verified X-User-* headers.
func JWTAuth(jwtMgr *auth.Manager) gin.HandlerFunc {
	return func(c *gin.Context) {
		if isPublicRoute(c.Request.Method, c.Request.URL.Path) {
			c.Next()
			return
		}

		authHeader := strings.TrimSpace(c.GetHeader("Authorization"))
		if len(authHeader) < 8 || !strings.EqualFold(authHeader[:7], "Bearer ") {
			response.Error(c, http.StatusUnauthorized, response.CodeUnauthorized, "missing or invalid authorization header")
			return
		}

		tokenStr := strings.TrimSpace(authHeader[7:])
		claims, err := jwtMgr.Verify(tokenStr)
		if err != nil {
			response.Error(c, http.StatusUnauthorized, response.CodeUnauthorized, "invalid or expired token")
			return
		}

		uidStr := strconv.FormatInt(claims.Sub, 10)
		c.Request.Header.Set("X-User-Id", uidStr)
		c.Request.Header.Set("X-Username", claims.Username)
		c.Request.Header.Set("X-User-Role", claims.Role)

		c.Set("user_id", claims.Sub)
		c.Set("username", claims.Username)
		c.Set("user_role", claims.Role)
		c.Next()
	}
}
