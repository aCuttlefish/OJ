package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"

	"oj-microservices/problem-submission/internal/model"
)

const (
	problems    = "/api/v1/problems"
	submissions = "/api/v1/submissions"
	casesURL    = "/internal/v1/problems/1/testcases"
	detailURL   = "/internal/v1/submissions/42/detail"
	statusURL   = "/internal/v1/submissions/42/status"
	token       = "test-internal"
)

type stub struct {
	created                         model.NewProblem
	filter                          model.ProblemFilter
	submitted                       model.Submit
	key                             string
	userID, problemID, submissionID int64
	page, size                      int
	result                          model.Result
	err                             error
}

func (s *stub) ListProblems(_ context.Context, f model.ProblemFilter) (model.ProblemPage, error) {
	s.filter = f
	return model.ProblemPage{
		Items:      []model.Summary{{ID: 1, Title: "Sum"}},
		Total:      1,
		Page:       f.Page,
		PageSize:   f.PageSize,
		TotalPages: 1,
	}, s.err
}

func (s *stub) Problem(_ context.Context, id int64) (model.Problem, error) {
	return model.Problem{
		Summary: model.Summary{ID: id, Title: "Sum"},
		Samples: []model.Case{{Input: "sample", Output: "3"}},
	}, s.err
}

func (s *stub) CreateProblem(_ context.Context, p model.NewProblem) (int64, error) {
	s.created = p
	return 6, s.err
}

func (s *stub) AdminProblem(_ context.Context, id int64) (model.NewProblem, error) {
	return model.NewProblem{
		Problem:   model.Problem{Summary: model.Summary{ID: id, Title: "Sum"}, Samples: []model.Case{{Input: "1", Output: "2"}}},
		TestCases: []model.Case{{Input: "hidden", Output: "ok"}},
	}, s.err
}

func (s *stub) UpdateProblem(_ context.Context, id int64, p model.NewProblem) error {
	p.ID = id
	s.created = p
	return s.err
}

func (s *stub) Submit(_ context.Context, uid int64, key string, in model.Submit) (int64, error) {
	s.userID, s.key, s.submitted = uid, key, in
	return 42, s.err
}

func (s *stub) History(_ context.Context, uid, pid int64, page, size int) (model.History, error) {
	s.userID, s.problemID, s.page, s.size = uid, pid, page, size
	return model.History{}, s.err
}

func (s *stub) Submission(_ context.Context, id int64) (model.Submission, error) {
	return model.Submission{
		ID: id, UserID: 2, Submit: model.Submit{Code: "student source"}, Result: model.Result{Status: "AC"},
	}, s.err
}

func (s *stub) TestCases(_ context.Context, id int64) (model.TestCases, error) {
	return model.TestCases{ProblemID: id, TestCases: []model.Case{{Input: "hidden"}}}, s.err
}

func (s *stub) Detail(_ context.Context, id int64) (model.Detail, error) {
	return model.Detail{
		ID: id, UserID: 2, ProblemTitle: "Sum", TimeLimitMS: 1500,
		Submit: model.Submit{Code: "student source"}, Result: model.Result{Status: "WA"},
	}, s.err
}

func (s *stub) Update(_ context.Context, id int64, result model.Result) (bool, error) {
	s.submissionID, s.result = id, result
	return true, s.err
}

func init() { gin.SetMode(gin.TestMode) }

func router(s *stub) http.Handler { return New(s, token, 12, nil) }

type headers map[string]string

var (
	student  = headers{"X-User-Id": "2", "X-User-Role": "user", "X-Username": "student1"}
	admin    = headers{"X-User-Id": "1", "X-User-Role": "admin"}
	internal = headers{"X-Internal-Token": token}
)

func request(t *testing.T, r http.Handler, method, url, body string, h headers, wantStatus, wantCode int) string {
	t.Helper()
	req := httptest.NewRequest(method, url, strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	for name, value := range h {
		req.Header.Set(name, value)
	}
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	var envelope struct {
		Code      *int            `json:"code"`
		Message   string          `json:"message"`
		RequestID string          `json:"request_id"`
		Data      json.RawMessage `json:"data"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &envelope); err != nil || w.Code != wantStatus ||
		envelope.Code == nil || *envelope.Code != wantCode || envelope.Message == "" || envelope.Data == nil {
		t.Fatalf("%s %s: want %d/%d, got %d %s", method, url, wantStatus, wantCode, w.Code, w.Body.String())
	}
	if id := envelope.RequestID; id != w.Header().Get("X-Request-Id") ||
		(h["X-Request-Id"] != "" && id != h["X-Request-Id"]) || uuid.Validate(id) != nil {
		t.Fatalf("invalid trace ID: %s", id)
	}
	if wantStatus == 202 && envelope.Message != "accepted" {
		t.Fatalf("unexpected acceptance message %q", envelope.Message)
	}
	if wantStatus >= 400 && string(envelope.Data) != "null" {
		t.Fatalf("error leaked data: %s", envelope.Data)
	}
	return string(envelope.Data)
}

func TestProblemVisibility(t *testing.T) {
	s := &stub{}
	r := router(s)
	for _, url := range []string{problems, problems + "/1"} {
		data := request(t, r, "GET", url, "", headers{"X-Request-Id": uuid.NewString()}, 200, 0)
		if !strings.Contains(data, `"title":"Sum"`) || strings.Contains(data, "test_cases") || strings.Contains(data, "hidden") {
			t.Errorf("public problem: %s", data)
		}
		if url != problems && !strings.Contains(data, "sample") {
			t.Errorf("missing samples: %s", data)
		}
	}
	request(t, r, "GET", problems+"/0", "", nil, 400, 40001)
	s.err = fmt.Errorf("problem: %w", model.ErrNotFound)
	request(t, r, "GET", problems+"/9", "", nil, 404, 40401)
}

func TestListProblemsPaginationAndSearch(t *testing.T) {
	s := &stub{}
	r := router(s)

	data := request(t, r, "GET", problems, "", nil, 200, 0)
	if s.filter != (model.ProblemFilter{Page: 1, PageSize: 20}) ||
		!strings.Contains(data, `"total":1`) || !strings.Contains(data, `"total_pages":1`) ||
		!strings.Contains(data, `"page":1`) || !strings.Contains(data, `"page_size":20`) {
		t.Fatalf("defaults: filter=%+v data=%s", s.filter, data)
	}

	request(t, r, "GET", problems+"?page=2&page_size=200&difficulty=Medium&keyword=+Two+", "", nil, 200, 0)
	want := model.ProblemFilter{Page: 2, PageSize: 100, Difficulty: "Medium", Keyword: "Two"}
	if s.filter != want {
		t.Fatalf("params: got %+v, want %+v", s.filter, want)
	}

	tooLong := strings.Repeat("a", 101)
	for _, query := range []string{"page=0", "page_size=-1", "difficulty=easy", "keyword=" + tooLong} {
		request(t, r, "GET", problems+"?"+query, "", nil, 400, 40001)
	}
}

func TestUserAuthenticationPrecedesValidation(t *testing.T) {
	r := router(&stub{})
	for _, route := range [][2]string{
		{"POST", problems}, {"POST", submissions}, {"GET", submissions}, {"GET", submissions + "/1"},
	} {
		for _, uid := range []string{"", "-1", "0", "+2", "2.3", "abc", "9223372036854775808"} {
			h := headers{"X-User-Id": uid, "X-User-Role": "admin"}
			request(t, r, route[0], route[1], "", h, 401, 40101)
		}
	}
}

func TestCreateProblem(t *testing.T) {
	const valid = `{"title":"题目","description":"add","difficulty":"Easy","input_desc":"two","output_desc":"one",
		"samples":[{"input":"sample","output":"3"}],"test_cases":[{"input":"hidden","output":""}]}`
	s := &stub{}
	r := router(s)
	request(t, r, "POST", problems, valid, student, 403, 40301)
	for _, invalid := range []string{
		strings.Replace(valid, "Easy", "easy", 1),
		strings.Replace(valid, `"title":`, `"time_limit_ms":0,"title":`, 1),
		strings.Replace(valid, `,"output":""`, "", 1),
		strings.Replace(valid, `"sample"`, "null", 1),
		strings.Replace(valid, `{"input":"hidden","output":""}`, "", 1),
	} {
		request(t, r, "POST", problems, invalid, admin, 400, 40001)
	}
	if s.created.Title != "" {
		t.Fatal("invalid create reached service")
	}
	data := request(t, r, "POST", problems, valid, admin, 201, 0)
	p := s.created
	if data != `{"id":6}` || p.TimeLimitMS != 2000 || p.MemoryLimitMB != 256 ||
		len(p.Samples) != 1 || p.Samples[0].Input != "sample" || len(p.TestCases) != 1 || p.TestCases[0].Input != "hidden" {
		t.Fatalf("created %s %+v", data, p)
	}
}

func TestAdminProblemAndUpdateProblem(t *testing.T) {
	const valid = `{"title":"新标题","description":"desc","difficulty":"Medium","input_desc":"in","output_desc":"out",
		"time_limit_ms":1500,"memory_limit_mb":128,
		"samples":[{"input":"1","output":"2"}],"test_cases":[{"input":"h1","output":"o1"}]}`
	s := &stub{}
	r := router(s)
	request(t, r, "GET", problems+"/1/admin", "", student, 403, 40301)
	request(t, r, "PUT", problems+"/1", valid, student, 403, 40301)

	got := request(t, r, "GET", problems+"/1/admin", "", admin, 200, 0)
	if !strings.Contains(got, `"test_cases"`) || !strings.Contains(got, "hidden") {
		t.Fatalf("admin GET missing hidden test cases: %s", got)
	}
	res := request(t, r, "PUT", problems+"/1", valid, admin, 200, 0)
	if res != `{"id":1}` || s.created.ID != 1 || s.created.Title != "新标题" || s.created.MemoryLimitMB != 128 {
		t.Fatalf("admin PUT unexpected: res=%s created=%+v", res, s.created)
	}
	request(t, r, "PUT", problems+"/1", strings.Replace(valid, "128", "8", 1), admin, 400, 40001)
	s.err = model.ErrNotFound
	request(t, r, "PUT", problems+"/99", valid, admin, 404, 40401)
}

func TestSubmit(t *testing.T) {
	s := &stub{}
	r := router(s)
	valid := `{"problem_id":1,"language":"python","code":"print('a')\n "}`
	for _, invalid := range []string{
		"", "null", valid + "{}", strings.Replace(valid, "python", "Python", 1),
		`{"problem_id":0,"language":"cpp","code":"x"}`,
		`{"problem_id":1,"language":"cpp","code":"  \n"}`,
		`{"problem_id":1,"language":"cpp","code":"十五个字节"}`,
	} {
		request(t, r, "POST", submissions, invalid, student, 400, 40001)
	}
	if s.userID != 0 {
		t.Fatal("invalid submission reached service")
	}
	h := headers{"X-User-Id": "2", "Idempotency-Key": "first"}
	data := request(t, r, "POST", submissions, valid, h, 202, 0)
	if !strings.Contains(data, `"submission_id":42`) || !strings.Contains(data, `"status":"PENDING"`) ||
		s.userID != 2 || s.key != "first" || s.submitted.Code != "print('a')\n " {
		t.Fatalf("submission %s %+v", data, s)
	}
	s.err = model.ErrDuplicate
	request(t, r, "POST", submissions, valid, h, 409, 40901)
	s.err = model.ErrNotFound
	request(t, r, "POST", submissions, valid, student, 404, 40401)
	s.err = errors.New("publish failed")
	request(t, r, "POST", submissions, valid, student, 500, 50001)
}

func TestHistory(t *testing.T) {
	s := &stub{}
	r := router(s)
	data := request(t, r, "GET", submissions+"?user_id=1", "", student, 200, 0)
	if !strings.Contains(data, `"items":[]`) || s.userID != 2 || s.problemID != 0 || s.page != 1 || s.size != 20 {
		t.Fatalf("defaults %s %+v", data, s)
	}
	request(t, r, "GET", submissions+"?problem_id=6&page=4&page_size=200", "", student, 200, 0)
	if s.userID != 2 || s.problemID != 6 || s.page != 4 || s.size != 100 {
		t.Fatalf("pagination %+v", s)
	}
	for _, query := range []string{"page=-1", "page_size=0", "page=9223372036854775807", "problem_id=x"} {
		request(t, r, "GET", submissions+"?"+query, "", student, 400, 40001)
	}
}

func TestSubmissionOwnerOrAdmin(t *testing.T) {
	r := router(&stub{})
	for _, h := range []headers{student, admin} {
		data := request(t, r, "GET", submissions+"/42", "", h, 200, 0)
		if !strings.Contains(data, `"failed_case":null`) || !strings.Contains(data, "student source") {
			t.Fatalf("submission detail %s", data)
		}
	}
	request(t, r, "GET", submissions+"/42", "", headers{"X-User-Id": "3"}, 403, 40301)
}

func TestInternalRoutes(t *testing.T) {
	r := router(&stub{})
	for _, route := range [][2]string{{"GET", casesURL}, {"GET", detailURL}, {"PUT", statusURL}} {
		for _, h := range []headers{nil, admin, {"X-Internal-Token": "wrong"}} {
			request(t, r, route[0], route[1], "", h, 403, 40301)
		}
	}
	request(t, New(&stub{}, "", 12, nil), "GET", casesURL, "", nil, 403, 40301)
	cases := request(t, r, "GET", casesURL, "", internal, 200, 0)
	if !strings.Contains(cases, "hidden") || !strings.Contains(cases, `"test_cases":`) {
		t.Fatalf("hidden cases %s", cases)
	}
	data := request(t, r, "GET", detailURL, "", internal, 200, 0)
	var flat map[string]any
	if json.Unmarshal([]byte(data), &flat) != nil || flat["code"] != "student source" || flat["problem_title"] != "Sum" ||
		flat["time_limit_ms"] != float64(1500) || flat["status"] != "WA" {
		t.Fatalf("internal context %s", data)
	}
}

func TestPartialResults(t *testing.T) {
	s := &stub{}
	r := router(s)
	for _, invalid := range []string{`{}`, `{"status":"ac"}`, `{"status":"PENDING"}`, `{"status":"WA","failed_case":{"case_index":0}}`} {
		request(t, r, "PUT", statusURL, invalid, internal, 400, 40001)
	}
	for _, status := range []string{"JUDGING", "AC", "WA", "RE", "TLE", "MLE", "SE", "CE"} {
		data := request(t, r, "PUT", statusURL, `{"status":"`+status+`"}`, internal, 200, 0)
		if data != `{"updated":true}` || s.submissionID != 42 || s.result != (model.Result{Status: status}) {
			t.Fatalf("partial update %s %+v", data, s.result)
		}
	}
	request(t, r, "PUT", statusURL, `{"status":"JUDGING","total_cases":99}`, internal, 200, 0)
	if s.result.TotalCases != 0 {
		t.Fatal("JUDGING forwarded result fields")
	}
	long := strings.Repeat("汉", 501)
	request(t, r, "PUT", statusURL, `{"status":"TLE","failed_case":{"case_index":1,"input":"`+long+`","actual":""}}`, internal, 200, 0)
	if fc := s.result.FailedCase; fc == nil || fc.CaseIndex != 1 || fc.Input != strings.Repeat("汉", 500) || fc.Actual != "" {
		t.Fatalf("failed case %+v", fc)
	}
}

func TestHealthAndMetrics(t *testing.T) {
	deps := map[string]string{"opengauss": "ok", "redis": "ok", "rabbitmq": "ok"}
	r := New(&stub{}, token, 12, func(ctx context.Context) map[string]string {
		if _, ok := ctx.Deadline(); !ok {
			t.Error("dependency check missing timeout")
		}
		return deps
	})
	first := httptest.NewRecorder()
	r.ServeHTTP(first, httptest.NewRequest("GET", "/metrics", nil))
	if !strings.Contains(first.Body.String(), "http_requests_total") ||
		!strings.Contains(first.Body.String(), "http_request_duration_seconds") {
		t.Fatal("missing metrics on the first scrape")
	}
	for _, tc := range []struct {
		down, want string
		code       int
	}{{"", "ok", 200}, {"redis", "degraded", 200}, {"opengauss", "down", 503}, {"rabbitmq", "down", 503}} {
		if tc.down != "" {
			deps[tc.down] = "down"
		}
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest("GET", "/health", nil))
		if w.Code != tc.code || !strings.Contains(w.Body.String(), `"status":"`+tc.want+`"`) ||
			!strings.Contains(w.Body.String(), `"service":"problem-submission"`) || strings.Contains(w.Body.String(), `"data":`) {
			t.Fatalf("health %d %s", w.Code, w.Body.String())
		}
		if tc.down != "" {
			deps[tc.down] = "ok"
		}
	}
	request(t, r, "GET", submissions+"/42", "", student, 200, 0)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
	text := w.Body.String()
	if w.Code != 200 || strings.Contains(text, submissions+"/42") ||
		!strings.Contains(text, `http_requests_total{method="GET",path="/api/v1/submissions/:id",status="200"} 1`) ||
		!strings.Contains(text, `http_request_duration_seconds_count{method="GET",path="/api/v1/submissions/:id"} 1`) {
		t.Fatalf("metrics %d %s", w.Code, text)
	}
}
