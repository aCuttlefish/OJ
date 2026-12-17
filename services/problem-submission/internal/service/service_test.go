package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/redis/go-redis/v9"

	"oj-microservices/problem-submission/internal/model"
)

type fakeRepository struct {
	Repository
	problem    model.Problem
	submission model.Submission
	inserts    int64
	onInsert   func() error
	failedID   int64
}

func (r *fakeRepository) ListProblems(context.Context) ([]model.Summary, error) {
	return []model.Summary{r.problem.Summary}, nil
}

func (r *fakeRepository) Problem(context.Context, int64) (model.Problem, error) {
	return r.problem, nil
}

func (r *fakeRepository) CreateProblem(context.Context, model.NewProblem) (int64, error) {
	return 6, nil
}

func (r *fakeRepository) Submission(context.Context, int64) (model.Submission, error) {
	return r.submission, nil
}

func (r *fakeRepository) Update(_ context.Context, _ int64, result model.Result) (bool, error) {
	r.submission.Result = result
	return true, nil
}

func (r *fakeRepository) InsertSubmission(_ context.Context, userID int64, in model.Submit) (model.Task, error) {
	r.inserts++
	if r.onInsert != nil {
		if err := r.onInsert(); err != nil {
			return model.Task{}, err
		}
	}
	return model.Task{SubmissionID: r.inserts, UserID: userID, Submit: in, TimeLimitMS: 2000, MemoryLimitMB: 256}, nil
}

func (r *fakeRepository) PublishFailed(ctx context.Context, id int64) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	r.failedID = id
	return nil
}

type fakePublisher struct {
	tasks []model.Task
	err   error
}

func (p *fakePublisher) Publish(ctx context.Context, task model.Task) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	p.tasks = append(p.tasks, task)
	return p.err
}

func newTestService(t *testing.T, cache bool) (*Service, *fakeRepository, *fakePublisher, *miniredis.Miniredis) {
	t.Helper()
	server := miniredis.RunT(t)
	client := redis.NewClient(&redis.Options{Addr: server.Addr(), MaxRetries: -1, DialTimeout: 200 * time.Millisecond})
	t.Cleanup(func() { client.Close() })
	repo := &fakeRepository{
		problem: model.Problem{Summary: model.Summary{ID: 1, Title: "A+B"}},
		submission: model.Submission{
			ID: 7, UserID: 2, Result: model.Result{Status: "AC"},
			Submit:    model.Submit{ProblemID: 1, Language: "python", Code: "print(3)"},
			CreatedAt: time.Unix(100, 0).UTC(), UpdatedAt: time.Unix(101, 0).UTC(),
		},
	}
	pub := &fakePublisher{}
	return New(repo, client, pub, cache), repo, pub, server
}

func checkReads(t *testing.T, svc *Service, title string, want model.Submission) {
	t.Helper()
	ctx := context.Background()
	list, err := svc.ListProblems(ctx)
	if err != nil || len(list) != 1 || list[0].Title != title {
		t.Fatalf("list = %+v, err = %v", list, err)
	}
	p, err := svc.Problem(ctx, 1)
	if err != nil || p.Title != title {
		t.Fatalf("problem = %+v, err = %v", p, err)
	}
	sub, err := svc.Submission(ctx, 7)
	if err != nil || sub != want {
		t.Fatalf("submission = %+v, want %+v, err = %v", sub, want, err)
	}
}

func TestReadCacheHitsAndExpiry(t *testing.T) {
	svc, repo, _, server := newTestService(t, true)
	original := repo.submission
	checkReads(t, svc, "A+B", original)
	for key, ttl := range map[string]time.Duration{
		"oj:problems:list": time.Minute,
		"oj:problem:1":     5 * time.Minute,
		"oj:submission:7":  2 * time.Minute,
	} {
		if got := server.TTL(key); got != ttl {
			t.Errorf("%s TTL = %s, want %s", key, got, ttl)
		}
	}
	repo.problem.Title, repo.submission.Code = "changed", "new code"
	checkReads(t, svc, "A+B", original)
	server.FastForward(5 * time.Minute)
	checkReads(t, svc, "changed", repo.submission)
}

func TestCacheDisabledBypassesBothReadsAndWrites(t *testing.T) {
	svc, repo, pub, server := newTestService(t, true)
	original := repo.submission
	checkReads(t, svc, "A+B", original)
	repo.problem.Title, repo.submission.Code = "changed", "new code"
	disabled := New(repo, svc.redis, pub, false)
	checkReads(t, disabled, "changed", repo.submission)
	checkReads(t, svc, "A+B", original)
	server.FlushAll()
	checkReads(t, disabled, "changed", repo.submission)
	if keys := server.Keys(); len(keys) != 0 {
		t.Fatalf("cache bypass still populated %v", keys)
	}
}

func TestOnlyTerminalSubmissionsAreCached(t *testing.T) {
	svc, repo, _, server := newTestService(t, true)
	ctx := context.Background()
	for _, status := range []string{"PENDING", "JUDGING", "WA"} {
		repo.submission.Status = status
		got, err := svc.Submission(ctx, 7)
		if err != nil || got.Status != status || server.Exists("oj:submission:7") != (status == "WA") {
			t.Fatalf("status %s: got %+v, err = %v, keys = %v", status, got, err, server.Keys())
		}
	}
}

func TestSuccessfulWritesInvalidateAffectedKeys(t *testing.T) {
	svc, repo, _, server := newTestService(t, true)
	ctx := context.Background()
	checkReads(t, svc, "A+B", repo.submission)
	if _, err := svc.CreateProblem(ctx, model.NewProblem{}); err != nil || server.Exists("oj:problems:list") {
		t.Fatalf("create: err = %v, keys = %v", err, server.Keys())
	}
	updated, err := svc.Update(ctx, 7, model.Result{Status: "AC", PassedCases: 5, TotalCases: 5})
	if err != nil || !updated || server.Exists("oj:submission:7") || !server.Exists("oj:problem:1") {
		t.Fatalf("update: updated = %v, err = %v, keys = %v", updated, err, server.Keys())
	}
	checkReads(t, svc, "A+B", repo.submission)
}

func TestRedisDownBypassesReadsButCannotReserveAnIdempotencyKey(t *testing.T) {
	svc, repo, pub, server := newTestService(t, true)
	server.Close()
	checkReads(t, svc, "A+B", repo.submission)
	ctx := context.Background()
	if _, err := svc.Submit(ctx, 2, "retry", repo.submission.Submit); err == nil || repo.inserts != 0 {
		t.Fatalf("unprotected submission: err = %v, inserts = %d", err, repo.inserts)
	}
	if _, err := svc.Submit(ctx, 2, "", repo.submission.Submit); err != nil || len(pub.tasks) != 1 {
		t.Fatalf("submission without key: err = %v, tasks = %v", err, pub.tasks)
	}
}

func TestIdempotencyIsUserScopedAndExpiresEvenWithCacheDisabled(t *testing.T) {
	svc, repo, pub, server := newTestService(t, false)
	ctx := context.Background()
	in := repo.submission.Submit
	id, err := svc.Submit(ctx, 2, "retry", in)
	want := model.Task{SubmissionID: id, UserID: 2, Submit: in, TimeLimitMS: 2000, MemoryLimitMB: 256}
	if err != nil || id != 1 || len(pub.tasks) != 1 || pub.tasks[0] != want || server.TTL("oj:idem:2:retry") != 30*time.Second {
		t.Fatalf("first submission: id = %d, err = %v, tasks = %v", id, err, pub.tasks)
	}
	server.FastForward(29 * time.Second)
	if _, err := svc.Submit(ctx, 2, "retry", in); !errors.Is(err, model.ErrDuplicate) || repo.inserts != 1 || len(pub.tasks) != 1 {
		t.Fatalf("duplicate: err = %v, inserts = %d, tasks = %v", err, repo.inserts, pub.tasks)
	}
	if _, err := svc.Submit(ctx, 3, "retry", in); err != nil {
		t.Fatalf("different user: %v", err)
	}
	server.FastForward(time.Second)
	if _, err := svc.Submit(ctx, 2, "retry", in); err != nil || repo.inserts != 3 || len(pub.tasks) != 3 {
		t.Fatalf("expired key: err = %v, inserts = %d, tasks = %v", err, repo.inserts, pub.tasks)
	}
}

func TestInsertFailureReleasesReservationEvenAfterClientCancellation(t *testing.T) {
	svc, repo, pub, server := newTestService(t, true)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	repo.onInsert = func() error {
		cancel()
		return model.ErrNotFound
	}
	if _, err := svc.Submit(ctx, 2, "retry", repo.submission.Submit); !errors.Is(err, model.ErrNotFound) ||
		server.Exists("oj:idem:2:retry") || len(pub.tasks) != 0 {
		t.Fatalf("insert failure: err = %v, keys = %v, tasks = %v", err, server.Keys(), pub.tasks)
	}
	repo.onInsert = nil
	if _, err := svc.Submit(context.Background(), 2, "retry", repo.submission.Submit); err != nil || len(pub.tasks) != 1 {
		t.Fatalf("retry: err = %v, tasks = %v", err, pub.tasks)
	}
}

func TestLateInsertFailureDoesNotUnlockAnotherRequest(t *testing.T) {
	svc, repo, _, server := newTestService(t, true)
	const key = "oj:idem:2:retry"
	repo.onInsert = func() error {
		server.FastForward(31 * time.Second)
		if err := server.Set(key, "second request"); err != nil {
			t.Fatal(err)
		}
		return model.ErrNotFound
	}
	if _, err := svc.Submit(context.Background(), 2, "retry", repo.submission.Submit); !errors.Is(err, model.ErrNotFound) {
		t.Fatal(err)
	}
	if owner, err := server.Get(key); err != nil || owner != "second request" {
		t.Fatalf("reservation owner = %q, err = %v", owner, err)
	}
}

func TestPublishFailureMarksCommittedSubmissionAndKeepsReservation(t *testing.T) {
	svc, repo, pub, server := newTestService(t, true)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	repo.onInsert = func() error {
		cancel()
		return nil
	}
	pub.err = errors.New("broker unavailable")
	id, err := svc.Submit(ctx, 2, "retry", repo.submission.Submit)
	if !errors.Is(err, pub.err) || id != 0 || repo.failedID != 1 || !server.Exists("oj:idem:2:retry") {
		t.Fatalf("publish failure: id = %d, err = %v, failed ID = %d, keys = %v", id, err, repo.failedID, server.Keys())
	}
	if _, err := svc.Submit(context.Background(), 2, "retry", repo.submission.Submit); !errors.Is(err, model.ErrDuplicate) ||
		repo.inserts != 1 || len(pub.tasks) != 1 {
		t.Fatalf("retry: err = %v, inserts = %d, tasks = %v", err, repo.inserts, pub.tasks)
	}
}
