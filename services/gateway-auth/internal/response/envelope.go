package response

import (
	"net/http"

	"github.com/gin-gonic/gin"
)

// Frozen business error codes from docs/03-api-contract.md.
const (
	CodeOK             = 0
	CodeValidation     = 40001
	CodeUnauthorized   = 40101
	CodeForbidden      = 40301
	CodeNotFound       = 40401
	CodeConflict       = 40901
	CodeRateLimited    = 42901
	CodeInternal       = 50001
	CodeCircuitOpen    = 50301
	CodeLLMDegraded    = 50302
)

// Envelope defines the unified JSON response envelope.
type Envelope struct {
	Code      int         `json:"code"`
	Message   string      `json:"message"`
	Data      interface{} `json:"data"`
	RequestID string      `json:"request_id"`
}

// GetRequestID retrieves request_id from Gin context.
func GetRequestID(c *gin.Context) string {
	if v, ok := c.Get("request_id"); ok {
		if s, ok := v.(string); ok && s != "" {
			return s
		}
	}
	return c.GetHeader("X-Request-Id")
}

// JSON sends a standard success envelope.
func JSON(c *gin.Context, httpStatus int, data interface{}) {
	c.JSON(httpStatus, Envelope{
		Code:      CodeOK,
		Message:   "ok",
		Data:      data,
		RequestID: GetRequestID(c),
	})
}

// Error aborts the Gin chain and writes a standard error envelope.
func Error(c *gin.Context, httpStatus int, code int, message string) {
	c.AbortWithStatusJSON(httpStatus, Envelope{
		Code:      code,
		Message:   message,
		Data:      nil,
		RequestID: GetRequestID(c),
	})
}

// OK writes 200 ok.
func OK(c *gin.Context, data interface{}) {
	JSON(c, http.StatusOK, data)
}

// Created writes 201 ok.
func Created(c *gin.Context, data interface{}) {
	JSON(c, http.StatusCreated, data)
}
