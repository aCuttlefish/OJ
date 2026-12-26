// Package api exposes the public OJ routes and the authenticated worker/agent API.
package api

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"strings"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"

	"oj-microservices/problem-submission/internal/model"
)

type Service interface {
	ListProblems(context.Context, model.ProblemFilter) (model.ProblemPage, error)
	Problem(context.Context, int64) (model.Problem, error)
	AdminProblem(context.Context, int64) (model.NewProblem, error)
	CreateProblem(context.Context, model.NewProblem) (int64, error)
	UpdateProblem(context.Context, int64, model.NewProblem) error
	Submit(context.Context, int64, string, model.Submit) (int64, error)
	History(ctx context.Context, userID, problemID int64, page, size int) (model.History, error)
	Submission(context.Context, int64) (model.Submission, error)
	TestCases(context.Context, int64) (model.TestCases, error)
	Detail(context.Context, int64) (model.Detail, error)
	Update(context.Context, int64, model.Result) (bool, error)
}

type handler struct {
	svc          Service
	maxCodeBytes int
}

func New(s Service, token string, maxCodeBytes int, health func(context.Context) map[string]string) *gin.Engine {
	h := handler{svc: s, maxCodeBytes: maxCodeBytes}
	r := gin.New()
	r.RedirectTrailingSlash = false
	measure, scrape := metrics()
	r.Use(requestID, measure, gin.CustomRecoveryWithWriter(nil, func(c *gin.Context, _ any) {
		fail(c, http.StatusInternalServerError)
	}))
	r.GET("/metrics", scrape)
	r.GET("/health", checkHealth(health))
	r.NoRoute(func(c *gin.Context) { fail(c, http.StatusNotFound) })

	public := r.Group("/api/v1")
	public.GET("/problems", h.listProblems)
	public.GET("/problems/:id", withID(h.problem))

	user := public.Group("", requireUser)
	user.GET("/problems/:id/admin", withID(h.adminProblem))
	user.POST("/problems", h.createProblem)
	user.PUT("/problems/:id", withID(h.updateProblem))
	user.POST("/submissions", h.submit)
	user.GET("/submissions", h.history)
	user.GET("/submissions/:id", withID(h.submission))

	internal := r.Group("/internal/v1", requireToken(token))
	internal.GET("/problems/:id/testcases", withID(h.testCases))
	internal.GET("/submissions/:id/detail", withID(h.detail))
	internal.PUT("/submissions/:id/status", withID(h.update))
	return r
}

func requestID(c *gin.Context) {
	id := strings.TrimSpace(c.GetHeader("X-Request-Id"))
	if id == "" {
		id = uuid.NewString()
	}
	c.Header("X-Request-Id", id)
	c.Set("requestID", id)
}

func requireUser(c *gin.Context) {
	uid, ok := positiveID(c.GetHeader("X-User-Id"))
	if !ok {
		fail(c, http.StatusUnauthorized)
		return
	}
	c.Set("userID", uid)
	c.Set("username", c.GetHeader("X-Username"))
	c.Set("role", c.GetHeader("X-User-Role"))
}

func requireToken(token string) gin.HandlerFunc {
	return func(c *gin.Context) {
		if token == "" || subtle.ConstantTimeCompare([]byte(c.GetHeader("X-Internal-Token")), []byte(token)) != 1 {
			fail(c, http.StatusForbidden)
		}
	}
}

func positiveID(s string) (int64, bool) {
	id, err := strconv.ParseUint(s, 10, 63)
	return int64(id), err == nil && id > 0
}

func withID(next func(*gin.Context, int64)) gin.HandlerFunc {
	return func(c *gin.Context) {
		id, ok := positiveID(c.Param("id"))
		if !ok {
			fail(c, http.StatusBadRequest)
			return
		}
		next(c, id)
	}
}

// Reject trailing values as well as malformed or empty JSON.
func decode(c *gin.Context, dest any) bool {
	dec := json.NewDecoder(c.Request.Body)
	return dec.Decode(dest) == nil && dec.Decode(new(any)) == io.EOF
}

func respond(c *gin.Context, status int, data any, err error) {
	switch {
	case errors.Is(err, model.ErrNotFound):
		fail(c, http.StatusNotFound)
	case errors.Is(err, model.ErrDuplicate):
		fail(c, http.StatusConflict)
	case err != nil:
		fail(c, http.StatusInternalServerError)
	default:
		message := "ok"
		if status == http.StatusAccepted {
			message = "accepted"
		}
		c.JSON(status, gin.H{"code": 0, "message": message, "data": data, "request_id": c.GetString("requestID")})
	}
}

func fail(c *gin.Context, status int) {
	c.AbortWithStatusJSON(status, gin.H{
		"code": status*100 + 1, "message": http.StatusText(status),
		"data": nil, "request_id": c.GetString("requestID"),
	})
}
