package handler

import (
	"errors"
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"
	"golang.org/x/crypto/bcrypt"

	"oj-microservices/gateway-auth/internal/auth"
	"oj-microservices/gateway-auth/internal/repo"
	"oj-microservices/gateway-auth/internal/response"
)

// AuthHandler handles /api/v1/auth/* endpoints.
type AuthHandler struct {
	users  repo.UserRepository
	jwtMgr *auth.Manager
}

// NewAuthHandler constructs an AuthHandler.
func NewAuthHandler(users repo.UserRepository, jwtMgr *auth.Manager) *AuthHandler {
	return &AuthHandler{users: users, jwtMgr: jwtMgr}
}

type authRequest struct {
	Username string `json:"username"`
	Password string `json:"password"`
}

// Register handles POST /api/v1/auth/register.
func (h *AuthHandler) Register(c *gin.Context) {
	var req authRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		response.Error(c, http.StatusBadRequest, response.CodeValidation, "invalid JSON request body")
		return
	}

	username := strings.TrimSpace(req.Username)
	if len(username) < 3 || len(username) > 64 {
		response.Error(c, http.StatusBadRequest, response.CodeValidation, "username length must be between 3 and 64 characters")
		return
	}
	if len(req.Password) < 6 || len([]byte(req.Password)) > 72 {
		response.Error(c, http.StatusBadRequest, response.CodeValidation, "password length must be between 6 and 72 bytes")
		return
	}

	hashBytes, err := bcrypt.GenerateFromPassword([]byte(req.Password), 10)
	if err != nil {
		response.Error(c, http.StatusInternalServerError, response.CodeInternal, "failed to hash password")
		return
	}

	u, err := h.users.CreateUser(c.Request.Context(), username, string(hashBytes), "user")
	if err != nil {
		if errors.Is(err, repo.ErrUserExists) {
			response.Error(c, http.StatusConflict, response.CodeConflict, "username already exists")
			return
		}
		response.Error(c, http.StatusInternalServerError, response.CodeInternal, "failed to create user")
		return
	}

	response.Created(c, gin.H{
		"id":       u.ID,
		"username": u.Username,
		"role":     u.Role,
	})
}

// Login handles POST /api/v1/auth/login.
func (h *AuthHandler) Login(c *gin.Context) {
	var req authRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		response.Error(c, http.StatusBadRequest, response.CodeValidation, "invalid JSON request body")
		return
	}

	username := strings.TrimSpace(req.Username)
	if username == "" || req.Password == "" {
		response.Error(c, http.StatusBadRequest, response.CodeValidation, "username and password are required")
		return
	}
	if len([]byte(req.Password)) > 72 {
		response.Error(c, http.StatusUnauthorized, response.CodeUnauthorized, "invalid username or password")
		return
	}

	u, err := h.users.GetByUsername(c.Request.Context(), username)
	if err != nil {
		if errors.Is(err, repo.ErrUserNotFound) {
			response.Error(c, http.StatusUnauthorized, response.CodeUnauthorized, "invalid username or password")
			return
		}
		response.Error(c, http.StatusInternalServerError, response.CodeInternal, "failed to query user")
		return
	}

	if u.PasswordHash == repo.SeedSentinel {
		response.Error(c, http.StatusUnauthorized, response.CodeUnauthorized, "account not initialized")
		return
	}

	if err := bcrypt.CompareHashAndPassword([]byte(u.PasswordHash), []byte(req.Password)); err != nil {
		response.Error(c, http.StatusUnauthorized, response.CodeUnauthorized, "invalid username or password")
		return
	}

	token, err := h.jwtMgr.Generate(u.ID, u.Username, u.Role)
	if err != nil {
		response.Error(c, http.StatusInternalServerError, response.CodeInternal, "failed to sign token")
		return
	}

	response.OK(c, gin.H{
		"token": token,
		"user": gin.H{
			"id":       u.ID,
			"username": u.Username,
			"role":     u.Role,
		},
	})
}

// Me handles GET /api/v1/auth/me.
func (h *AuthHandler) Me(c *gin.Context) {
	uid, _ := c.Get("user_id")
	username, _ := c.Get("username")
	role, _ := c.Get("user_role")
	response.OK(c, gin.H{
		"id":       uid,
		"username": username,
		"role":     role,
	})
}
