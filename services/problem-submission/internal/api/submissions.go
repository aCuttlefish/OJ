package api

import (
	"math"
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"

	"oj-microservices/problem-submission/internal/model"
)

func (h handler) submit(c *gin.Context) {
	var in model.Submit
	// A JSON escape (e.g. \u000a) can take six bytes for one byte of source.
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, 6*int64(h.maxCodeBytes)+4096)
	if !decode(c, &in) || in.ProblemID <= 0 || (in.Language != "cpp" && in.Language != "python") ||
		strings.TrimSpace(in.Code) == "" || len(in.Code) > h.maxCodeBytes {
		fail(c, http.StatusBadRequest)
		return
	}
	id, err := h.svc.Submit(c.Request.Context(), c.GetInt64("userID"), c.GetHeader("Idempotency-Key"), in)
	respond(c, http.StatusAccepted, gin.H{"submission_id": id, "status": "PENDING"}, err)
}

func (h handler) history(c *gin.Context) {
	var problemID int64
	if value, present := c.GetQuery("problem_id"); present {
		id, ok := positiveID(value)
		if !ok {
			fail(c, http.StatusBadRequest)
			return
		}
		problemID = id
	}
	page, pageOK := positiveID(c.DefaultQuery("page", "1"))
	size, sizeOK := positiveID(c.DefaultQuery("page_size", "20"))
	size = min(size, 100)
	if !pageOK || !sizeOK || page > math.MaxInt || page-1 > math.MaxInt/size {
		fail(c, http.StatusBadRequest)
		return
	}
	history, err := h.svc.History(c.Request.Context(), c.GetInt64("userID"), problemID, int(page), int(size))
	if history.Items == nil {
		history.Items = []model.HistoryItem{}
	}
	respond(c, http.StatusOK, history, err)
}

func (h handler) submission(c *gin.Context, id int64) {
	sub, err := h.svc.Submission(c.Request.Context(), id)
	if err == nil && sub.UserID != c.GetInt64("userID") && c.GetString("role") != "admin" {
		fail(c, http.StatusForbidden)
		return
	}
	respond(c, http.StatusOK, sub, err)
}

func (h handler) detail(c *gin.Context, id int64) {
	detail, err := h.svc.Detail(c.Request.Context(), id)
	respond(c, http.StatusOK, detail, err)
}

func (h handler) update(c *gin.Context, id int64) {
	var result model.Result
	if !decode(c, &result) || (result.Status != "JUDGING" && !model.Terminal(result.Status)) {
		fail(c, http.StatusBadRequest)
		return
	}
	switch result.Status {
	case "JUDGING":
		result = model.Result{Status: "JUDGING"}
	case "WA", "TLE", "MLE", "RE":
		if fc := result.FailedCase; fc != nil {
			if fc.CaseIndex < 1 {
				fail(c, http.StatusBadRequest)
				return
			}
			fc.Input, fc.Expected, fc.Actual = truncate(fc.Input), truncate(fc.Expected), truncate(fc.Actual)
		}
	default:
		result.FailedCase = nil
	}
	updated, err := h.svc.Update(c.Request.Context(), id, result)
	respond(c, http.StatusOK, gin.H{"updated": updated}, err)
}

func truncate(s string) string {
	count := 0
	for i := range s {
		if count == 500 {
			return s[:i]
		}
		count++
	}
	return s
}
