package api

import (
	"math"
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/gin-gonic/gin"

	"oj-microservices/problem-submission/internal/model"
)

func (h handler) listProblems(c *gin.Context) {
	page, pageOK := positiveID(c.DefaultQuery("page", "1"))
	size, sizeOK := positiveID(c.DefaultQuery("page_size", "20"))
	size = min(size, 100)
	if !pageOK || !sizeOK || page > math.MaxInt || page-1 > math.MaxInt/size {
		fail(c, http.StatusBadRequest)
		return
	}
	difficulty := strings.TrimSpace(c.Query("difficulty"))
	if difficulty != "" && difficulty != "Easy" && difficulty != "Medium" && difficulty != "Hard" {
		fail(c, http.StatusBadRequest)
		return
	}
	keyword := strings.TrimSpace(c.Query("keyword"))
	if utf8.RuneCountInString(keyword) > 100 {
		fail(c, http.StatusBadRequest)
		return
	}
	res, err := h.svc.ListProblems(c.Request.Context(), model.ProblemFilter{
		Page:       int(page),
		PageSize:   int(size),
		Keyword:    keyword,
		Difficulty: difficulty,
	})
	if res.Items == nil {
		res.Items = []model.Summary{}
	}
	respond(c, http.StatusOK, res, err)
}

func (h handler) problem(c *gin.Context, id int64) {
	// model.Problem has public samples only; the hidden cases use a separate route and type.
	p, err := h.svc.Problem(c.Request.Context(), id)
	respond(c, http.StatusOK, p, err)
}

func (h handler) testCases(c *gin.Context, id int64) {
	cases, err := h.svc.TestCases(c.Request.Context(), id)
	respond(c, http.StatusOK, cases, err)
}

// Empty stdin or stdout is valid. Pointers distinguish "" from a missing field.
type caseInput struct {
	Input  *string `json:"input"`
	Output *string `json:"output"`
}

func casesFrom(inputs []caseInput) ([]model.Case, bool) {
	if inputs == nil {
		return nil, false
	}
	cases := make([]model.Case, len(inputs))
	for i, pair := range inputs {
		if pair.Input == nil || pair.Output == nil {
			return nil, false
		}
		cases[i] = model.Case{Input: *pair.Input, Output: *pair.Output}
	}
	return cases, true
}

const maxProblemBodyBytes = 8 << 20 // 8 MiB limit protects service memory on large imports.

func decodeProblemPayload(c *gin.Context) (model.NewProblem, bool) {
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxProblemBodyBytes)
	var body struct {
		model.Problem
		Samples   []caseInput `json:"samples"`
		TestCases []caseInput `json:"test_cases"`
	}
	p := &body.Problem
	p.TimeLimitMS, p.MemoryLimitMB = 2000, 256
	if !decode(c, &body) || strings.TrimSpace(p.Title) == "" || utf8.RuneCountInString(p.Title) > 128 ||
		strings.TrimSpace(p.Description) == "" || strings.TrimSpace(p.InputDesc) == "" || strings.TrimSpace(p.OutputDesc) == "" ||
		(p.Difficulty != "Easy" && p.Difficulty != "Medium" && p.Difficulty != "Hard") ||
		p.TimeLimitMS <= 0 || p.TimeLimitMS > 60000 || p.TimeLimitMS > math.MaxInt32 ||
		p.MemoryLimitMB < 16 || p.MemoryLimitMB > 4096 || p.MemoryLimitMB > math.MaxInt32 {
		return model.NewProblem{}, false
	}
	samples, samplesOK := casesFrom(body.Samples)
	cases, casesOK := casesFrom(body.TestCases)
	if !samplesOK || !casesOK || len(cases) == 0 {
		return model.NewProblem{}, false
	}
	p.Samples = samples
	return model.NewProblem{Problem: *p, TestCases: cases}, true
}

func (h handler) adminProblem(c *gin.Context, id int64) {
	if c.GetString("role") != "admin" {
		fail(c, http.StatusForbidden)
		return
	}
	p, err := h.svc.AdminProblem(c.Request.Context(), id)
	respond(c, http.StatusOK, p, err)
}

func (h handler) createProblem(c *gin.Context) {
	if c.GetString("role") != "admin" {
		fail(c, http.StatusForbidden)
		return
	}
	in, ok := decodeProblemPayload(c)
	if !ok {
		fail(c, http.StatusBadRequest)
		return
	}
	in.ID = 0 // IDs are assigned by the database.
	id, err := h.svc.CreateProblem(c.Request.Context(), in)
	respond(c, http.StatusCreated, gin.H{"id": id}, err)
}

func (h handler) updateProblem(c *gin.Context, id int64) {
	if c.GetString("role") != "admin" {
		fail(c, http.StatusForbidden)
		return
	}
	in, ok := decodeProblemPayload(c)
	if !ok {
		fail(c, http.StatusBadRequest)
		return
	}
	in.ID = id
	err := h.svc.UpdateProblem(c.Request.Context(), id, in)
	respond(c, http.StatusOK, gin.H{"id": id}, err)
}
