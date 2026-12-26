// Package service coordinates the database, disposable read cache and judge queue.
package service

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"math/rand/v2"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"

	"oj-microservices/problem-submission/internal/model"
)

type Repository interface {
	ListProblems(context.Context, model.ProblemFilter) (model.ProblemPage, error)
	Problem(context.Context, int64) (model.Problem, error)
	AdminProblem(context.Context, int64) (model.NewProblem, error)
	CreateProblem(context.Context, model.NewProblem) (int64, error)
	UpdateProblem(context.Context, int64, model.NewProblem) error
	TestCases(context.Context, int64) (model.TestCases, error)
	InsertSubmission(context.Context, int64, model.Submit) (model.Task, error)
	PublishFailed(context.Context, int64) error
	ExpireStale(context.Context, time.Duration) ([]int64, error)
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
	redis            *redis.Client
	publisher        Publisher
	cache            bool
	jitter           func(time.Duration) time.Duration
	listFlight       flightGroup[model.ProblemPage]
	problemFlight    flightGroup[model.Problem]
	submissionFlight flightGroup[model.Submission]
}

func defaultJitter(base time.Duration) time.Duration {
	if base < 5 {
		return base
	}
	return base + time.Duration(rand.Int64N(int64(base/5)))
}

func New(db Repository, r *redis.Client, p Publisher, cache bool) *Service {
	return &Service{Repository: db, redis: r, publisher: p, cache: cache, jitter: defaultJitter}
}

const (
	listVerKey        = "oj:problems:list:ver"
	notFoundSentinel  = "__NOT_FOUND__"
	listBaseTTL       = time.Minute
	problemBaseTTL    = 5 * time.Minute
	submissionBaseTTL = 2 * time.Minute
	notFoundBaseTTL   = 30 * time.Second
	flightTimeout     = 5 * time.Second
)

func (s *Service) ttl(base time.Duration) time.Duration {
	if s.jitter == nil {
		return base
	}
	return s.jitter(base)
}

func (s *Service) getCached(ctx context.Context, key string, dest any) (hit bool, notFound bool) {
	if !s.cache {
		return false, false
	}
	raw, err := s.redis.Get(ctx, key).Bytes()
	if err != nil {
		return false, false
	}
	if string(raw) == notFoundSentinel {
		return true, true
	}
	return json.Unmarshal(raw, dest) == nil, false
}

func (s *Service) put(ctx context.Context, key string, value any, ttl time.Duration) {
	if !s.cache {
		return
	}
	if raw, err := json.Marshal(value); err == nil {
		_ = s.redis.Set(ctx, key, raw, ttl).Err()
	}
}

func (s *Service) putNotFound(ctx context.Context, key string) {
	if !s.cache {
		return
	}
	_ = s.redis.Set(ctx, key, notFoundSentinel, s.ttl(notFoundBaseTTL)).Err()
}

func (s *Service) listVersion(ctx context.Context) (string, bool) {
	if !s.cache {
		return "", false
	}
	v, err := s.redis.Get(ctx, listVerKey).Result()
	if errors.Is(err, redis.Nil) {
		return "0", true
	}
	if err != nil {
		return "", false
	}
	return v, true
}

func (s *Service) ListProblems(ctx context.Context, filter model.ProblemFilter) (model.ProblemPage, error) {
	filter.Keyword = strings.TrimSpace(filter.Keyword)
	// Bypass Redis for free-text searches to avoid polluting cache with arbitrary keywords,
	// while still coalescing identical concurrent queries via singleflight.
	if filter.Keyword != "" {
		flightKey := fmt.Sprintf("search:p%d:s%d:d%s:k%s",
			filter.Page, filter.PageSize, filter.Difficulty, strings.ToLower(filter.Keyword))
		return s.listFlight.Do(flightKey, func() (model.ProblemPage, error) {
			dbCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), flightTimeout)
			defer cancel()
			return s.Repository.ListProblems(dbCtx, filter)
		})
	}

	ver, cacheable := s.listVersion(ctx)
	cacheKey := fmt.Sprintf("oj:problems:list:v%s:p%d:s%d:d%s", ver, filter.Page, filter.PageSize, filter.Difficulty)
	if cacheable {
		var page model.ProblemPage
		if hit, _ := s.getCached(ctx, cacheKey, &page); hit && page.Items != nil {
			return page, nil
		}
	}

	flightKey := fmt.Sprintf("list:v%s:p%d:s%d:d%s", ver, filter.Page, filter.PageSize, filter.Difficulty)
	return s.listFlight.Do(flightKey, func() (model.ProblemPage, error) {
		dbCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), flightTimeout)
		defer cancel()
		if cacheable {
			var page model.ProblemPage
			if hit, _ := s.getCached(dbCtx, cacheKey, &page); hit && page.Items != nil {
				return page, nil
			}
		}
		page, err := s.Repository.ListProblems(dbCtx, filter)
		if err == nil && cacheable {
			s.put(dbCtx, cacheKey, page, s.ttl(listBaseTTL))
		}
		return page, err
	})
}

func (s *Service) Problem(ctx context.Context, id int64) (model.Problem, error) {
	key := fmt.Sprintf("oj:problem:%d", id)
	var problem model.Problem
	if hit, notFound := s.getCached(ctx, key, &problem); hit {
		if notFound {
			return model.Problem{}, model.ErrNotFound
		}
		if problem.ID == id {
			return problem, nil
		}
	}
	return s.problemFlight.Do(key, func() (model.Problem, error) {
		dbCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), flightTimeout)
		defer cancel()
		var cached model.Problem
		if hit, notFound := s.getCached(dbCtx, key, &cached); hit {
			if notFound {
				return model.Problem{}, model.ErrNotFound
			}
			if cached.ID == id {
				return cached, nil
			}
		}
		p, err := s.Repository.Problem(dbCtx, id)
		if errors.Is(err, model.ErrNotFound) {
			s.putNotFound(dbCtx, key)
			return model.Problem{}, err
		}
		if err == nil {
			s.put(dbCtx, key, p, s.ttl(problemBaseTTL))
		}
		return p, err
	})
}

func (s *Service) CreateProblem(ctx context.Context, in model.NewProblem) (int64, error) {
	id, err := s.Repository.CreateProblem(ctx, in)
	if err == nil {
		// Atomic version bump invalidates every cached page and difficulty slice without KEYS scan.
		_ = s.redis.Incr(ctx, listVerKey).Err()
		_ = s.redis.Del(ctx, fmt.Sprintf("oj:problem:%d", id)).Err()
	}
	return id, err
}

func (s *Service) AdminProblem(ctx context.Context, id int64) (model.NewProblem, error) {
	return s.Repository.AdminProblem(ctx, id)
}

func (s *Service) UpdateProblem(ctx context.Context, id int64, in model.NewProblem) error {
	if err := s.Repository.UpdateProblem(ctx, id, in); err != nil {
		return err
	}
	_ = s.redis.Del(ctx, fmt.Sprintf("oj:problem:%d", id)).Err()
	_ = s.redis.Incr(ctx, listVerKey).Err()
	return nil
}

func (s *Service) ExpireStale(ctx context.Context, olderThan time.Duration) (int, error) {
	ids, err := s.Repository.ExpireStale(ctx, olderThan)
	if err != nil {
		return 0, err
	}
	for _, id := range ids {
		_ = s.redis.Del(ctx, fmt.Sprintf("oj:submission:%d", id)).Err()
	}
	return len(ids), nil
}

func (s *Service) RunStaleSweeper(ctx context.Context, interval, olderThan time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			sweepCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
			count, err := s.ExpireStale(sweepCtx, olderThan)
			cancel()
			if err != nil {
				slog.Warn("stale submission sweep failed", "error", err)
			} else if count > 0 {
				slog.Warn("expired stale submissions to SE", "count", count, "older_than", olderThan.String())
			}
		}
	}
}

func (s *Service) Submission(ctx context.Context, id int64) (model.Submission, error) {
	key := fmt.Sprintf("oj:submission:%d", id)
	var sub model.Submission
	if hit, notFound := s.getCached(ctx, key, &sub); hit {
		if notFound {
			return model.Submission{}, model.ErrNotFound
		}
		if sub.ID == id && sub.UserID > 0 && model.Terminal(sub.Status) {
			return sub, nil
		}
	}
	return s.submissionFlight.Do(key, func() (model.Submission, error) {
		dbCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), flightTimeout)
		defer cancel()
		var cached model.Submission
		if hit, notFound := s.getCached(dbCtx, key, &cached); hit {
			if notFound {
				return model.Submission{}, model.ErrNotFound
			}
			if cached.ID == id && cached.UserID > 0 && model.Terminal(cached.Status) {
				return cached, nil
			}
		}
		got, err := s.Repository.Submission(dbCtx, id)
		if errors.Is(err, model.ErrNotFound) {
			s.putNotFound(dbCtx, key)
			return model.Submission{}, err
		}
		if err == nil && model.Terminal(got.Status) {
			s.put(dbCtx, key, got, s.ttl(submissionBaseTTL))
		}
		return got, err
	})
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
	_ = s.redis.Del(context.WithoutCancel(ctx), fmt.Sprintf("oj:submission:%d", task.SubmissionID)).Err()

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
