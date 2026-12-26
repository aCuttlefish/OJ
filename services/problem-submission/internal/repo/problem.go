// Package repo stores problems and submissions in OpenGauss.
package repo

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"

	"oj-microservices/problem-submission/internal/model"
)

type Store struct {
	db *sql.DB
}

func New(db *sql.DB) *Store { return &Store{db: db} }

func lookupError(err error) error {
	if errors.Is(err, sql.ErrNoRows) {
		return model.ErrNotFound
	}
	return err
}

func escapeLike(s string) string {
	r := strings.NewReplacer(`\`, `\\`, `%`, `\%`, `_`, `\_`)
	return r.Replace(s)
}

// Only the internal TestCases query reads hidden inputs and expected outputs.
const summaryColumns = `id, title, difficulty, time_limit_ms, memory_limit_mb`

func (s *Store) ListProblems(ctx context.Context, filter model.ProblemFilter) (model.ProblemPage, error) {
	out := model.ProblemPage{Items: []model.Summary{}, Page: filter.Page, PageSize: filter.PageSize}
	if filter.Page < 1 || filter.PageSize < 1 {
		return out, errors.New("invalid pagination")
	}

	var conds []string
	var args []any
	if filter.Difficulty != "" {
		args = append(args, filter.Difficulty)
		conds = append(conds, fmt.Sprintf("difficulty = $%d", len(args)))
	}
	if kw := strings.TrimSpace(filter.Keyword); kw != "" {
		pattern := "%" + escapeLike(strings.ToLower(kw)) + "%"
		numStr := strings.TrimPrefix(kw, "#")
		if idVal, err := strconv.ParseUint(numStr, 10, 63); err == nil && idVal > 0 {
			args = append(args, int64(idVal), pattern)
			conds = append(conds, fmt.Sprintf(`(id = $%d OR LOWER(title) LIKE $%d ESCAPE '\')`, len(args)-1, len(args)))
		} else {
			args = append(args, pattern)
			conds = append(conds, fmt.Sprintf(`LOWER(title) LIKE $%d ESCAPE '\'`, len(args)))
		}
	}

	where := ""
	if len(conds) > 0 {
		where = " WHERE " + strings.Join(conds, " AND ")
	}
	if err := s.db.QueryRowContext(ctx, `SELECT COUNT(*) FROM problems`+where, args...).Scan(&out.Total); err != nil {
		return out, err
	}
	if out.Total > 0 {
		out.TotalPages = int((out.Total + int64(filter.PageSize) - 1) / int64(filter.PageSize))
	}
	// Compare page numbers before multiplying to avoid overflowing the offset.
	if out.Total == 0 || int64(filter.Page-1) > (out.Total-1)/int64(filter.PageSize) {
		return out, nil
	}

	offset := int64(filter.Page-1) * int64(filter.PageSize)
	queryArgs := append(append([]any{}, args...), filter.PageSize, offset)
	query := fmt.Sprintf(`SELECT %s FROM problems%s ORDER BY id ASC LIMIT $%d OFFSET $%d`,
		summaryColumns, where, len(args)+1, len(args)+2)
	rows, err := s.db.QueryContext(ctx, query, queryArgs...)
	if err != nil {
		return out, err
	}
	defer rows.Close()

	for rows.Next() {
		var p model.Summary
		if err := rows.Scan(&p.ID, &p.Title, &p.Difficulty, &p.TimeLimitMS, &p.MemoryLimitMB); err != nil {
			return out, err
		}
		out.Items = append(out.Items, p)
	}
	return out, rows.Err()
}

func (s *Store) Problem(ctx context.Context, id int64) (model.Problem, error) {
	var p model.Problem
	var samples []byte
	err := s.db.QueryRowContext(ctx, `SELECT `+summaryColumns+`,
		description, input_desc, output_desc, sample_cases_json FROM problems WHERE id = $1`, id).
		Scan(&p.ID, &p.Title, &p.Difficulty, &p.TimeLimitMS, &p.MemoryLimitMB,
			&p.Description, &p.InputDesc, &p.OutputDesc, &samples)
	if err != nil {
		return p, lookupError(err)
	}
	err = json.Unmarshal(samples, &p.Samples)
	return p, err
}

func (s *Store) AdminProblem(ctx context.Context, id int64) (model.NewProblem, error) {
	var p model.NewProblem
	var samples, tests []byte
	err := s.db.QueryRowContext(ctx, `SELECT `+summaryColumns+`,
		description, input_desc, output_desc, sample_cases_json, test_cases_json FROM problems WHERE id = $1`, id).
		Scan(&p.ID, &p.Title, &p.Difficulty, &p.TimeLimitMS, &p.MemoryLimitMB,
			&p.Description, &p.InputDesc, &p.OutputDesc, &samples, &tests)
	if err != nil {
		return p, lookupError(err)
	}
	if err := json.Unmarshal(samples, &p.Samples); err != nil {
		return p, err
	}
	if err := json.Unmarshal(tests, &p.TestCases); err != nil {
		return p, err
	}
	if p.Samples == nil {
		p.Samples = []model.Case{}
	}
	if p.TestCases == nil {
		p.TestCases = []model.Case{}
	}
	return p, nil
}

func (s *Store) UpdateProblem(ctx context.Context, id int64, in model.NewProblem) error {
	if in.Samples == nil {
		in.Samples = []model.Case{}
	}
	samples, err := json.Marshal(in.Samples)
	if err != nil {
		return err
	}
	tests, err := json.Marshal(in.TestCases)
	if err != nil {
		return err
	}
	res, err := s.db.ExecContext(ctx, `UPDATE problems SET
		title = $1, difficulty = $2, description = $3, input_desc = $4, output_desc = $5,
		sample_cases_json = $6, test_cases_json = $7, time_limit_ms = $8, memory_limit_mb = $9
		WHERE id = $10`,
		in.Title, in.Difficulty, in.Description, in.InputDesc, in.OutputDesc,
		string(samples), string(tests), in.TimeLimitMS, in.MemoryLimitMB, id)
	if err != nil {
		return err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if n == 0 {
		return model.ErrNotFound
	}
	return nil
}

func (s *Store) CreateProblem(ctx context.Context, in model.NewProblem) (int64, error) {
	if in.Samples == nil {
		in.Samples = []model.Case{}
	}
	samples, err := json.Marshal(in.Samples)
	if err != nil {
		return 0, err
	}
	tests, err := json.Marshal(in.TestCases)
	if err != nil {
		return 0, err
	}
	var id int64
	err = s.db.QueryRowContext(ctx, `INSERT INTO problems
		(title, difficulty, description, input_desc, output_desc, sample_cases_json,
		 test_cases_json, time_limit_ms, memory_limit_mb)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING id`,
		in.Title, in.Difficulty, in.Description, in.InputDesc, in.OutputDesc,
		string(samples), string(tests), in.TimeLimitMS, in.MemoryLimitMB).Scan(&id)
	return id, err
}

func (s *Store) TestCases(ctx context.Context, id int64) (model.TestCases, error) {
	var tc model.TestCases
	var tests []byte
	err := s.db.QueryRowContext(ctx, `SELECT id, time_limit_ms, memory_limit_mb, test_cases_json
		FROM problems WHERE id = $1`, id).
		Scan(&tc.ProblemID, &tc.TimeLimitMS, &tc.MemoryLimitMB, &tests)
	if err != nil {
		return tc, lookupError(err)
	}
	if err := json.Unmarshal(tests, &tc.TestCases); err != nil {
		return tc, err
	}
	if len(tc.TestCases) == 0 {
		return tc, errors.New("problem has no test cases")
	}
	return tc, nil
}
