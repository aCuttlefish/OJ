// Package service coordinates the database, disposable read cache and judge queue.
package service

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"

	"oj-microservices/problem-submission/internal/model"
)

type Repository interface {
	ListProblems(context.Context) ([]model.Summary, error)
	Problem(context.Context, int64) (model.Problem, error)
	CreateProblem(context.Context, model.NewProblem) (int64, error)
	TestCases(context.Context, int64) (model.TestCases, error)
	InsertSubmission(context.Context, int64, model.Submit) (model.Task, error)
	PublishFailed(context.Context, int64) error
	History(context.Context, int64, int64, int, int) (model.History, error)
	Submission(context.Context, int64) (model.Submission, error)
	Detail(context.Context, int64) (model.Detail, error)
	Update(context.Context, int64, model.Result) (bool, error)
}

type Publisher interface {
	Publish(context.Context, model.Task) error
}

type Service struct {
	Repository
	redis     *redis.Client
	publisher Publisher
	cache     bool
}

func New(db Repository, r *redis.Client, p Publisher, cache bool) *Service {
	return &Service{Repository: db, redis: r, publisher: p, cache: cache}
}

const listKey = "oj:problems:list"

func (s *Service) get(ctx context.Context, key string, dest any) bool {
	if !s.cache {
		return false
	}
	raw, err := s.redis.Get(ctx, key).Bytes()
	return err == nil && json.Unmarshal(raw, dest) == nil
}

func (s *Service) put(ctx context.Context, key string, value any, ttl time.Duration) {
	if !s.cache {
		return
	}
	if raw, err := json.Marshal(value); err == nil {
		_ = s.redis.Set(ctx, key, raw, ttl).Err()
	}
}

func (s *Service) ListProblems(ctx context.Context) ([]model.Summary, error) {
	var list []model.Summary
	if s.get(ctx, listKey, &list) && list != nil {
		return list, nil
	}
	list, err := s.Repository.ListProblems(ctx)
	if err == nil {
		s.put(ctx, listKey, list, time.Minute)
	}
	return list, err
}

func (s *Service) Problem(ctx context.Context, id int64) (model.Problem, error) {
	key := fmt.Sprintf("oj:problem:%d", id)
	var problem model.Problem
	if s.get(ctx, key, &problem) && problem.ID == id {
		return problem, nil
	}
	problem, err := s.Repository.Problem(ctx, id)
	if err == nil {
		s.put(ctx, key, problem, 5*time.Minute)
	}
	return problem, err
}

func (s *Service) CreateProblem(ctx context.Context, in model.NewProblem) (int64, error) {
	id, err := s.Repository.CreateProblem(ctx, in)
	if err == nil {
		_ = s.redis.Del(ctx, listKey).Err()
	}
	return id, err
}

func (s *Service) Submission(ctx context.Context, id int64) (model.Submission, error) {
	key := fmt.Sprintf("oj:submission:%d", id)
	var sub model.Submission
	if s.get(ctx, key, &sub) && sub.ID == id && sub.UserID > 0 && model.Terminal(sub.Status) {
		return sub, nil
	}
	sub, err := s.Repository.Submission(ctx, id)
	if err == nil && model.Terminal(sub.Status) {
		s.put(ctx, key, sub, 2*time.Minute)
	}
	return sub, err
}

func (s *Service) Update(ctx context.Context, id int64, result model.Result) (bool, error) {
	updated, err := s.Repository.Update(ctx, id, result)
	if err == nil && updated && model.Terminal(result.Status) {
		_ = s.redis.Del(ctx, fmt.Sprintf("oj:submission:%d", id)).Err()
	}
	return updated, err
}

// Only the request which acquired the lock may release it on an insert failure.
var release = redis.NewScript(`
 if redis.call("GET", KEYS[1]) == ARGV[1] then
  return redis.call("DEL", KEYS[1])
 end
 return 0`)

func (s *Service) Submit(ctx context.Context, userID int64, key string, in model.Submit) (int64, error) {
	var lock, owner string
	if key != "" {
		lock = fmt.Sprintf("oj:idem:%d:%s", userID, key)
		owner = uuid.NewString()
		ok, err := s.redis.SetNX(ctx, lock, owner, 30*time.Second).Result()
		// A cache miss can fall back to SQL. A failed lock cannot prove uniqueness.
		if err != nil {
			return 0, fmt.Errorf("reserve submission: %w", err)
		}
		if !ok {
			return 0, model.ErrDuplicate
		}
	}
	task, err := s.InsertSubmission(ctx, userID, in)
	if err != nil {
		if lock != "" {
			cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Second)
			defer cancel()
			_ = release.Run(cleanup, s.redis, []string{lock}, owner).Err()
		}
		return 0, err
	}

	// Once committed, finish delivery even if the original HTTP client disconnects.
	delivery, cancel := context.WithTimeout(context.WithoutCancel(ctx), 4*time.Second)
	defer cancel()
	if err = s.publisher.Publish(delivery, task); err != nil {
		cleanup, done := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Second)
		defer done()
		if markErr := s.PublishFailed(cleanup, task.SubmissionID); markErr != nil {
			slog.Error("cannot mark failed delivery", "submission_id", task.SubmissionID, "error", markErr)
		}
		slog.Error("judge delivery failed", "submission_id", task.SubmissionID, "error", err)
		return 0, fmt.Errorf("publish submission: %w", err)
	}
	return task.SubmissionID, nil
}
