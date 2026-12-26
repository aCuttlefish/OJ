// Package model defines the public, internal and AMQP payloads from docs/03.
package model

import (
	"errors"
	"time"
)

var (
	ErrNotFound  = errors.New("not found")
	ErrDuplicate = errors.New("duplicate submission")
)

type Summary struct {
	ID            int64  `json:"id"`
	Title         string `json:"title"`
	Difficulty    string `json:"difficulty"`
	TimeLimitMS   int    `json:"time_limit_ms"`
	MemoryLimitMB int    `json:"memory_limit_mb"`
}

type ProblemFilter struct {
	Page       int
	PageSize   int
	Keyword    string
	Difficulty string
}

type ProblemPage struct {
	Items      []Summary `json:"items"`
	Total      int64     `json:"total"`
	Page       int       `json:"page"`
	PageSize   int       `json:"page_size"`
	TotalPages int       `json:"total_pages"`
}

type Case struct {
	Input  string `json:"input"`
	Output string `json:"output"`
}

type Problem struct {
	Summary
	Description string `json:"description"`
	InputDesc   string `json:"input_desc"`
	OutputDesc  string `json:"output_desc"`
	Samples     []Case `json:"samples"`
}

type NewProblem struct {
	Problem
	TestCases []Case `json:"test_cases"`
}

type TestCases struct {
	ProblemID     int64  `json:"problem_id"`
	TimeLimitMS   int    `json:"time_limit_ms"`
	MemoryLimitMB int    `json:"memory_limit_mb"`
	TestCases     []Case `json:"test_cases"`
}

type Submit struct {
	ProblemID int64  `json:"problem_id"`
	Language  string `json:"language"`
	Code      string `json:"code"`
}

type Task struct {
	Submit
	SubmissionID  int64     `json:"submission_id"`
	UserID        int64     `json:"user_id"`
	TimeLimitMS   int       `json:"time_limit_ms"`
	MemoryLimitMB int       `json:"memory_limit_mb"`
	CreatedAt     time.Time `json:"created_at"`
}

type FailedCase struct {
	CaseIndex int    `json:"case_index"`
	Input     string `json:"input"`
	Expected  string `json:"expected"`
	Actual    string `json:"actual"`
}

type Result struct {
	Status      string      `json:"status"`
	TimeMS      int         `json:"time_ms"`
	MemoryKB    int         `json:"memory_kb"`
	PassedCases int         `json:"passed_cases"`
	TotalCases  int         `json:"total_cases"`
	ErrorOutput string      `json:"error_output"`
	FailedCase  *FailedCase `json:"failed_case"`
}

func Terminal(status string) bool {
	switch status {
	case "AC", "WA", "TLE", "MLE", "RE", "CE", "SE":
		return true
	}
	return false
}

type Submission struct {
	ID     int64 `json:"id"`
	UserID int64 `json:"user_id"`
	Submit
	Result
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
}

type HistoryItem struct {
	ID           int64     `json:"id"`
	ProblemID    int64     `json:"problem_id"`
	ProblemTitle string    `json:"problem_title"`
	Language     string    `json:"language"`
	Status       string    `json:"status"`
	TimeMS       int       `json:"time_ms"`
	MemoryKB     int       `json:"memory_kb"`
	PassedCases  int       `json:"passed_cases"`
	TotalCases   int       `json:"total_cases"`
	CreatedAt    time.Time `json:"created_at"`
}

type History struct {
	Items []HistoryItem `json:"items"`
	Total int64         `json:"total"`
}

type Detail struct {
	ID     int64 `json:"id"`
	UserID int64 `json:"user_id"`
	Submit
	Result
	ProblemTitle       string `json:"problem_title"`
	ProblemDescription string `json:"problem_description"`
	InputDesc          string `json:"input_desc"`
	OutputDesc         string `json:"output_desc"`
	Samples            []Case `json:"samples"`
	TimeLimitMS        int    `json:"time_limit_ms"`
	MemoryLimitMB      int    `json:"memory_limit_mb"`
}
