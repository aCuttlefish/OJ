package repo

import (
	"context"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"

	"oj-microservices/problem-submission/internal/model"
)

func mockStore(t *testing.T) (*Store, sqlmock.Sqlmock) {
	t.Helper()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := mock.ExpectationsWereMet(); err != nil {
			t.Error(err)
		}
		db.Close()
	})
	return New(db), mock
}

var submittedAt = time.Date(2026, 12, 14, 20, 0, 0, 0, time.FixedZone("CST", 8*3600))

func TestPublicQueriesOnlyReadPublicFields(t *testing.T) {
	s, mock := mockStore(t)
	ctx := context.Background()
	const cols = "id, title, difficulty, time_limit_ms, memory_limit_mb"
	mock.ExpectQuery(`^SELECT COUNT\(\*\) FROM problems$`).
		WillReturnRows(sqlmock.NewRows([]string{"count"}).AddRow(1))
	mock.ExpectQuery("^SELECT " + cols + ` FROM problems ORDER BY id ASC LIMIT \$1 OFFSET \$2$`).
		WithArgs(20, 0).
		WillReturnRows(sqlmock.NewRows(strings.Split(cols, ", ")).AddRow(1, "A+B", "Easy", 2000, 256))
	page, err := s.ListProblems(ctx, model.ProblemFilter{Page: 1, PageSize: 20})
	if err != nil || page.Total != 1 || page.TotalPages != 1 || page.Page != 1 || page.PageSize != 20 ||
		len(page.Items) != 1 || page.Items[0].Title != "A+B" {
		t.Fatalf("list = %+v, err = %v", page, err)
	}
	const detail = cols + ", description, input_desc, output_desc, sample_cases_json"
	mock.ExpectQuery("^" + regexp.QuoteMeta("SELECT "+detail+" FROM problems WHERE id = $1") + "$").
		WithArgs(1).WillReturnRows(sqlmock.NewRows(strings.Split(detail, ", ")).
		AddRow(1, "A+B", "Easy", 2000, 256, "求和", "a b", "sum", `[{"input":"1 2\n","output":"3\n"}]`))
	p, err := s.Problem(ctx, 1)
	if err != nil || p.Summary != page.Items[0] || len(p.Samples) != 1 || p.Samples[0].Output != "3\n" {
		t.Fatalf("problem = %+v, err = %v", p, err)
	}
}

func TestListProblemsFiltersSearchAndEscapesWildcards(t *testing.T) {
	s, mock := mockStore(t)
	ctx := context.Background()
	const cols = "id, title, difficulty, time_limit_ms, memory_limit_mb"

	// Difficulty + text keyword with % and _ wildcards escaped.
	whereText := ` WHERE difficulty = $1 AND LOWER(title) LIKE $2 ESCAPE '\'`
	mock.ExpectQuery("^" + regexp.QuoteMeta("SELECT COUNT(*) FROM problems"+whereText) + "$").
		WithArgs("Medium", `%a\_b\%c%`).
		WillReturnRows(sqlmock.NewRows([]string{"count"}).AddRow(25))
	mock.ExpectQuery("^" + regexp.QuoteMeta("SELECT "+cols+" FROM problems"+whereText+" ORDER BY id ASC LIMIT $3 OFFSET $4") + "$").
		WithArgs("Medium", `%a\_b\%c%`, 10, 10).
		WillReturnRows(sqlmock.NewRows(strings.Split(cols, ", ")).AddRow(12, "a_b%c", "Medium", 2000, 256))
	page, err := s.ListProblems(ctx, model.ProblemFilter{Page: 2, PageSize: 10, Difficulty: "Medium", Keyword: "A_b%C"})
	if err != nil || page.Total != 25 || page.TotalPages != 3 || len(page.Items) != 1 || page.Items[0].ID != 12 {
		t.Fatalf("text filter = %+v, err = %v", page, err)
	}

	// Numeric keyword ("#5" and "5") matches either exact id or title substring.
	whereNum := ` WHERE (id = $1 OR LOWER(title) LIKE $2 ESCAPE '\')`
	for _, kw := range []string{"#5", "5"} {
		mock.ExpectQuery("^" + regexp.QuoteMeta("SELECT COUNT(*) FROM problems"+whereNum) + "$").
			WithArgs(int64(5), "%"+kw+"%").
			WillReturnRows(sqlmock.NewRows([]string{"count"}).AddRow(1))
		mock.ExpectQuery("^" + regexp.QuoteMeta("SELECT "+cols+" FROM problems"+whereNum+" ORDER BY id ASC LIMIT $3 OFFSET $4") + "$").
			WithArgs(int64(5), "%"+kw+"%", 20, 0).
			WillReturnRows(sqlmock.NewRows(strings.Split(cols, ", ")).AddRow(5, "Count Primes", "Medium", 1000, 128))
		got, err := s.ListProblems(ctx, model.ProblemFilter{Page: 1, PageSize: 20, Keyword: kw})
		if err != nil || got.Total != 1 || len(got.Items) != 1 || got.Items[0].ID != 5 {
			t.Fatalf("numeric keyword %q = %+v, err = %v", kw, got, err)
		}
	}

	// Page past end skips SELECT data query and returns empty slice with accurate metadata.
	mock.ExpectQuery(`^SELECT COUNT\(\*\) FROM problems$`).
		WillReturnRows(sqlmock.NewRows([]string{"count"}).AddRow(3))
	empty, err := s.ListProblems(ctx, model.ProblemFilter{Page: 3, PageSize: 2})
	if err != nil || empty.Total != 3 || empty.TotalPages != 2 || empty.Items == nil || len(empty.Items) != 0 {
		t.Fatalf("empty page = %+v, err = %v", empty, err)
	}
}

func TestCreateProblemSeparatesSamplesAndTests(t *testing.T) {
	s, mock := mockStore(t)
	in := model.NewProblem{
		Problem: model.Problem{
			Summary:     model.Summary{Title: "输出", Difficulty: "Easy", TimeLimitMS: 100, MemoryLimitMB: 128},
			Description: "原样输出", InputDesc: "一行", OutputDesc: "一行",
			Samples: []model.Case{{Input: "公开\n", Output: "公开\n"}},
		},
		TestCases: []model.Case{{Input: "隐藏\n", Output: "隐藏\n"}},
	}
	mock.ExpectQuery("INSERT INTO problems .*sample_cases_json, test_cases_json, .* RETURNING id").
		WithArgs("输出", "Easy", "原样输出", "一行", "一行", `[{"input":"公开\n","output":"公开\n"}]`,
			`[{"input":"隐藏\n","output":"隐藏\n"}]`, 100, 128).
		WillReturnRows(sqlmock.NewRows([]string{"id"}).AddRow(6))
	id, err := s.CreateProblem(context.Background(), in)
	if err != nil || id != 6 {
		t.Fatalf("problem ID = %d, err = %v", id, err)
	}
}

func TestInsertSubmissionUsesProblemLimitsAndDatabaseTimestamp(t *testing.T) {
	s, mock := mockStore(t)
	ctx := context.Background()
	in := model.Submit{ProblemID: 5, Language: "python", Code: "print('a')"}
	tc := []string{"id", "time_limit_ms", "memory_limit_mb", "test_cases_json"}
	mock.ExpectQuery("SELECT .*test_cases_json FROM problems").WithArgs(5).
		WillReturnRows(sqlmock.NewRows(tc).AddRow(5, 1000, 128, `[{"input":"","output":"a"},{"input":"b","output":"b"}]`))
	mock.ExpectQuery("INSERT INTO submissions .*'PENDING'.* RETURNING id, created_at").
		WithArgs(2, 5, "python", in.Code, 2).
		WillReturnRows(sqlmock.NewRows([]string{"id", "created_at"}).AddRow(7, submittedAt))
	task, err := s.InsertSubmission(ctx, 2, in)
	want := model.Task{Submit: in, SubmissionID: 7, UserID: 2, TimeLimitMS: 1000, MemoryLimitMB: 128, CreatedAt: submittedAt.UTC()}
	if err != nil || task != want {
		t.Fatalf("task = %+v, err = %v", task, err)
	}

	mock.ExpectQuery("SELECT .*test_cases_json FROM problems").WithArgs(5).WillReturnRows(sqlmock.NewRows(tc))
	if _, err := s.InsertSubmission(ctx, 2, in); !errors.Is(err, model.ErrNotFound) {
		t.Fatalf("missing problem: %v", err)
	}
}

func TestHistoryScopesPaginationAndReturnsEmptyArrayPastLastPage(t *testing.T) {
	s, mock := mockStore(t)
	ctx := context.Background()
	filter := regexp.QuoteMeta("WHERE s.user_id = $1 AND (CAST($2 AS BIGINT) = 0 OR s.problem_id = $2)")
	mock.ExpectQuery("SELECT COUNT.*"+filter).WithArgs(2, 5).
		WillReturnRows(sqlmock.NewRows([]string{"total"}).AddRow(3))
	mock.ExpectQuery("SELECT .*p.title.* JOIN problems .*"+filter+` ORDER BY s.id DESC LIMIT \$3 OFFSET \$4`).
		WithArgs(2, 5, 2, 2).WillReturnRows(sqlmock.NewRows([]string{"id", "problem_id", "title", "language",
		"status", "time_ms", "memory_kb", "passed_cases", "total_cases", "created_at"}).
		AddRow(7, 5, "Count Primes", "python", "AC", 10, 20, 6, 6, submittedAt))
	h, err := s.History(ctx, 2, 5, 2, 2)
	if err != nil || h.Total != 3 || len(h.Items) != 1 || h.Items[0].ProblemTitle != "Count Primes" || h.Items[0].CreatedAt != submittedAt.UTC() {
		t.Fatalf("history = %+v, err = %v", h, err)
	}
	mock.ExpectQuery("SELECT COUNT.*"+filter).WithArgs(2, 0).
		WillReturnRows(sqlmock.NewRows([]string{"total"}).AddRow(3))
	h, err = s.History(ctx, 2, 0, 3, 2)
	if err != nil || h.Total != 3 || h.Items == nil || len(h.Items) != 0 {
		t.Fatalf("empty page = %+v, err = %v", h, err)
	}
}

func TestEmptyFailedCaseIsJSONNull(t *testing.T) {
	s, mock := mockStore(t)
	mock.ExpectQuery("SELECT .* FROM submissions s WHERE s.id").WithArgs(7).
		WillReturnRows(sqlmock.NewRows(strings.Split(submissionColumns, ",")).
			AddRow(7, 2, 5, "cpp", "code", "AC", 123, 456, 6, 6, "", "", submittedAt, submittedAt.Add(time.Second)))
	sub, err := s.Submission(context.Background(), 7)
	if err != nil || sub.FailedCase != nil || sub.UserID != 2 || sub.Code != "code" || sub.UpdatedAt != submittedAt.UTC().Add(time.Second) {
		t.Fatalf("submission = %+v, err = %v", sub, err)
	}
	raw, err := json.Marshal(sub)
	if err != nil || !strings.Contains(string(raw), `"failed_case":null`) {
		t.Fatalf("JSON = %s, err = %v", raw, err)
	}
}

func TestDetailIncludesProblemAndFailedCase(t *testing.T) {
	s, mock := mockStore(t)
	cols := append(strings.Split(submissionColumns, ","), "title", "description", "input", "output", "samples", "time", "memory")
	mock.ExpectQuery("SELECT .*p.sample_cases_json.* JOIN problems .* WHERE s.id").WithArgs(7).
		WillReturnRows(sqlmock.NewRows(cols).AddRow(7, 2, 5, "cpp", "code", "WA", 1, 2, 2, 6, "",
			`{"case_index":3,"input":"0","expected":"0","actual":"1"}`, submittedAt, submittedAt,
			"求和", "描述", "输入", "输出", `[{"input":"1 2","output":"3"}]`, 2000, 256))
	d, err := s.Detail(context.Background(), 7)
	if err != nil || d.UserID != 2 || d.Code != "code" || d.FailedCase == nil || d.FailedCase.CaseIndex != 3 ||
		d.ProblemTitle != "求和" || d.TimeLimitMS != 2000 || len(d.Samples) != 1 || d.Samples[0].Output != "3" {
		t.Fatalf("detail = %+v, err = %v", d, err)
	}
}

const activeOnly = `WHERE id = $1 AND status IN ('PENDING', 'JUDGING')`

func TestJudgingOnlyUpdatesStatusAndTimestamp(t *testing.T) {
	s, mock := mockStore(t)
	query := "UPDATE submissions SET status = 'JUDGING', updated_at = CURRENT_TIMESTAMP " + activeOnly
	mock.ExpectExec("^" + regexp.QuoteMeta(query) + "$").WithArgs(7).WillReturnResult(sqlmock.NewResult(0, 1))
	updated, err := s.Update(context.Background(), 7, model.Result{Status: "JUDGING", TotalCases: 99})
	if err != nil || !updated {
		t.Fatalf("JUDGING: updated = %v, err = %v", updated, err)
	}
}

func TestTerminalWritesPreserveOmittedTotalAndIgnoreDuplicates(t *testing.T) {
	s, mock := mockStore(t)
	ctx := context.Background()
	update := "UPDATE submissions SET .*" + regexp.QuoteMeta("CASE WHEN $6 = 0 THEN total_cases ELSE $6 END") +
		".*" + regexp.QuoteMeta(activeOnly) + "$"
	mock.ExpectExec(update).WithArgs(7, "SE", 0, 0, 0, 0, "error", "").WillReturnResult(sqlmock.NewResult(0, 1))
	ok, err := s.Update(ctx, 7, model.Result{Status: "SE", ErrorOutput: "error"})
	if err != nil || !ok {
		t.Fatalf("SE: updated = %v, err = %v", ok, err)
	}

	wa := model.Result{Status: "WA", TotalCases: 6, FailedCase: &model.FailedCase{CaseIndex: 1, Input: "0", Expected: "0", Actual: "1"}}
	mock.ExpectExec(update).WithArgs(7, "WA", 0, 0, 0, 6, "", `{"case_index":1,"input":"0","expected":"0","actual":"1"}`).
		WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectQuery("SELECT 1 FROM submissions").WithArgs(7).WillReturnRows(sqlmock.NewRows([]string{"exists"}).AddRow(1))
	if ok, err := s.Update(ctx, 7, wa); err != nil || ok {
		t.Fatalf("duplicate: updated = %v, err = %v", ok, err)
	}

	mock.ExpectExec(update).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectQuery("SELECT 1 FROM submissions").WithArgs(999).WillReturnRows(sqlmock.NewRows([]string{"exists"}))
	if ok, err := s.Update(ctx, 999, wa); !errors.Is(err, model.ErrNotFound) || ok {
		t.Fatalf("unknown submission: updated = %v, err = %v", ok, err)
	}
}

func TestPublishFailureCanOnlyChangePending(t *testing.T) {
	s, mock := mockStore(t)
	mock.ExpectExec(`UPDATE submissions SET status = 'SE'.* WHERE id = \$1 AND status = 'PENDING'$`).
		WithArgs(7).WillReturnResult(sqlmock.NewResult(0, 0))
	if err := s.PublishFailed(context.Background(), 7); err != nil {
		t.Fatal(err)
	}
}

func TestAdminProblemAndUpdateProblem(t *testing.T) {
	s, mock := mockStore(t)
	ctx := context.Background()
	const cols = "id, title, difficulty, time_limit_ms, memory_limit_mb, description, input_desc, output_desc, sample_cases_json, test_cases_json"
	mock.ExpectQuery("^" + regexp.QuoteMeta("SELECT "+cols+" FROM problems WHERE id = $1") + "$").
		WithArgs(5).WillReturnRows(sqlmock.NewRows(strings.Split(cols, ", ")).
		AddRow(5, "Count Primes", "Medium", 1000, 128, "desc", "in", "out",
			`[{"input":"10","output":"4"}]`, `[{"input":"100","output":"25"}]`))
	got, err := s.AdminProblem(ctx, 5)
	if err != nil || got.ID != 5 || len(got.TestCases) != 1 || got.TestCases[0].Output != "25" {
		t.Fatalf("admin problem = %+v, err = %v", got, err)
	}

	mock.ExpectExec("UPDATE problems SET .* WHERE id = \\$10").
		WithArgs("Count Primes", "Medium", "desc", "in", "out",
			`[{"input":"10","output":"4"}]`, `[{"input":"100","output":"25"}]`, 1000, 128, int64(5)).
		WillReturnResult(sqlmock.NewResult(0, 1))
	if err := s.UpdateProblem(ctx, 5, got); err != nil {
		t.Fatalf("update problem: %v", err)
	}

	mock.ExpectExec("UPDATE problems SET .* WHERE id = \\$10").
		WillReturnResult(sqlmock.NewResult(0, 0))
	if err := s.UpdateProblem(ctx, 999, got); !errors.Is(err, model.ErrNotFound) {
		t.Fatalf("missing problem update: %v", err)
	}
}

func TestExpireStaleMarksTimedOutSubmissionsSE(t *testing.T) {
	s, mock := mockStore(t)
	mock.ExpectQuery(`UPDATE submissions\s+SET status = 'SE'.*WHERE status IN \('PENDING', 'JUDGING'\) AND updated_at < \$1\s+RETURNING id`).
		WithArgs(sqlmock.AnyArg()).
		WillReturnRows(sqlmock.NewRows([]string{"id"}).AddRow(11).AddRow(12))
	ids, err := s.ExpireStale(context.Background(), 5*time.Minute)
	if err != nil || len(ids) != 2 || ids[0] != 11 || ids[1] != 12 {
		t.Fatalf("expire stale: ids=%v err=%v", ids, err)
	}
}
