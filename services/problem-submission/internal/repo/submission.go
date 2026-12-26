package repo

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"time"

	"oj-microservices/problem-submission/internal/model"
)

func (s *Store) InsertSubmission(ctx context.Context, userID int64, in model.Submit) (model.Task, error) {
	tc, err := s.TestCases(ctx, in.ProblemID)
	if err != nil {
		return model.Task{}, err
	}
	task := model.Task{
		Submit: in, UserID: userID,
		TimeLimitMS: tc.TimeLimitMS, MemoryLimitMB: tc.MemoryLimitMB,
	}
	err = s.db.QueryRowContext(ctx, `INSERT INTO submissions
		(user_id, problem_id, language, code, status, total_cases)
		VALUES ($1, $2, $3, $4, 'PENDING', $5) RETURNING id, created_at`,
		userID, in.ProblemID, in.Language, in.Code, len(tc.TestCases)).
		Scan(&task.SubmissionID, &task.CreatedAt)
	if err != nil {
		return model.Task{}, err
	}
	task.CreatedAt = task.CreatedAt.UTC()
	return task, nil
}

// A lost broker confirmation need not mean a lost task. Leave any submission
// that a worker has already picked up alone.
func (s *Store) PublishFailed(ctx context.Context, id int64) error {
	_, err := s.db.ExecContext(ctx, `UPDATE submissions SET status = 'SE', updated_at = CURRENT_TIMESTAMP
		WHERE id = $1 AND status = 'PENDING'`, id)
	return err
}

func (s *Store) History(ctx context.Context, userID, problemID int64, page, size int) (model.History, error) {
	h := model.History{Items: []model.HistoryItem{}}
	if page < 1 || size < 1 {
		return h, errors.New("invalid pagination")
	}
	const filter = ` WHERE s.user_id = $1 AND (CAST($2 AS BIGINT) = 0 OR s.problem_id = $2)`
	err := s.db.QueryRowContext(ctx, `SELECT COUNT(*) FROM submissions s`+filter, userID, problemID).Scan(&h.Total)
	if err != nil {
		return h, err
	}
	// Compare page numbers before multiplying to avoid overflowing the offset.
	if h.Total == 0 || int64(page-1) > (h.Total-1)/int64(size) {
		return h, nil
	}
	rows, err := s.db.QueryContext(ctx, `SELECT s.id, s.problem_id, p.title, s.language,
		s.status, s.time_ms, s.memory_kb, s.passed_cases, s.total_cases, s.created_at
		FROM submissions s JOIN problems p ON p.id = s.problem_id`+filter+`
		ORDER BY s.id DESC LIMIT $3 OFFSET $4`, userID, problemID, size, int64(page-1)*int64(size))
	if err != nil {
		return h, err
	}
	defer rows.Close()
	for rows.Next() {
		var item model.HistoryItem
		if err := rows.Scan(&item.ID, &item.ProblemID, &item.ProblemTitle, &item.Language,
			&item.Status, &item.TimeMS, &item.MemoryKB, &item.PassedCases, &item.TotalCases, &item.CreatedAt); err != nil {
			return h, err
		}
		item.CreatedAt = item.CreatedAt.UTC()
		h.Items = append(h.Items, item)
	}
	return h, rows.Err()
}

const submissionColumns = `s.id, s.user_id, s.problem_id, s.language, s.code,
	s.status, s.time_ms, s.memory_kb, s.passed_cases, s.total_cases,
	s.error_output, s.failed_case_json, s.created_at, s.updated_at`

func scanSubmission(row *sql.Row, extra ...any) (model.Submission, error) {
	var sub model.Submission
	var failed []byte
	fields := []any{
		&sub.ID, &sub.UserID, &sub.ProblemID, &sub.Language, &sub.Code,
		&sub.Status, &sub.TimeMS, &sub.MemoryKB, &sub.PassedCases, &sub.TotalCases,
		&sub.ErrorOutput, &failed, &sub.CreatedAt, &sub.UpdatedAt,
	}
	if err := row.Scan(append(fields, extra...)...); err != nil {
		return sub, lookupError(err)
	}
	sub.CreatedAt = sub.CreatedAt.UTC()
	sub.UpdatedAt = sub.UpdatedAt.UTC()
	// An empty TEXT column represents the absence of a failed case.
	if len(failed) > 0 {
		if err := json.Unmarshal(failed, &sub.FailedCase); err != nil {
			return sub, err
		}
	}
	return sub, nil
}

func (s *Store) Submission(ctx context.Context, id int64) (model.Submission, error) {
	return scanSubmission(s.db.QueryRowContext(ctx,
		`SELECT `+submissionColumns+` FROM submissions s WHERE s.id = $1`, id))
}

func (s *Store) Detail(ctx context.Context, id int64) (model.Detail, error) {
	var d model.Detail
	var samples []byte
	row := s.db.QueryRowContext(ctx, `SELECT `+submissionColumns+`,
		p.title, p.description, p.input_desc, p.output_desc, p.sample_cases_json,
		p.time_limit_ms, p.memory_limit_mb
		FROM submissions s JOIN problems p ON p.id = s.problem_id WHERE s.id = $1`, id)
	sub, err := scanSubmission(row, &d.ProblemTitle, &d.ProblemDescription, &d.InputDesc,
		&d.OutputDesc, &samples, &d.TimeLimitMS, &d.MemoryLimitMB)
	if err != nil {
		return d, err
	}
	d.ID, d.UserID, d.Submit, d.Result = sub.ID, sub.UserID, sub.Submit, sub.Result
	err = json.Unmarshal(samples, &d.Samples)
	return d, err
}

// Update guards each write in SQL so retries cannot overwrite a terminal verdict.
// A worker may resume a JUDGING submission after an unacknowledged delivery.
func (s *Store) Update(ctx context.Context, id int64, result model.Result) (bool, error) {
	const active = ` WHERE id = $1 AND status IN ('PENDING', 'JUDGING')`
	var res sql.Result
	var err error
	switch {
	case result.Status == "JUDGING":
		res, err = s.db.ExecContext(ctx, `UPDATE submissions SET status = 'JUDGING',
			updated_at = CURRENT_TIMESTAMP`+active, id)
	case model.Terminal(result.Status):
		var failed string
		if result.FailedCase != nil {
			data, err := json.Marshal(result.FailedCase)
			if err != nil {
				return false, err
			}
			failed = string(data)
		}
		res, err = s.db.ExecContext(ctx, `UPDATE submissions SET status = $2, time_ms = $3,
			memory_kb = $4, passed_cases = $5, total_cases = CASE WHEN $6 = 0 THEN total_cases ELSE $6 END,
			error_output = $7, failed_case_json = $8, updated_at = CURRENT_TIMESTAMP`+active,
			id, result.Status, result.TimeMS, result.MemoryKB, result.PassedCases,
			result.TotalCases, result.ErrorOutput, failed)
	default:
		return false, errors.New("invalid submission status")
	}
	if err != nil {
		return false, err
	}
	n, err := res.RowsAffected()
	if err != nil || n > 0 {
		return n > 0, err
	}

	// Ignoring a duplicate terminal callback is successful. A missing ID is a 404.
	var exists int
	err = s.db.QueryRowContext(ctx, `SELECT 1 FROM submissions WHERE id = $1`, id).Scan(&exists)
	return false, lookupError(err)
}

// ExpireStale marks long-running PENDING/JUDGING submissions as SE so dropped
// broker messages or crashed workers never leave users polling forever.
func (s *Store) ExpireStale(ctx context.Context, olderThan time.Duration) ([]int64, error) {
	cutoff := time.Now().UTC().Add(-olderThan)
	rows, err := s.db.QueryContext(ctx, `UPDATE submissions
		SET status = 'SE', error_output = '判题任务超时未完成，系统已自动终止', updated_at = CURRENT_TIMESTAMP
		WHERE status IN ('PENDING', 'JUDGING') AND updated_at < $1
		RETURNING id`, cutoff)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	ids := make([]int64, 0)
	for rows.Next() {
		var id int64
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}
