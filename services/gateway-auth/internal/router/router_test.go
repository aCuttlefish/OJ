package router_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"golang.org/x/crypto/bcrypt"

	"oj-microservices/gateway-auth/internal/auth"
	"oj-microservices/gateway-auth/internal/config"
	"oj-microservices/gateway-auth/internal/discovery"
	"oj-microservices/gateway-auth/internal/middleware"
	"oj-microservices/gateway-auth/internal/repo"
	"oj-microservices/gateway-auth/internal/response"
	"oj-microservices/gateway-auth/internal/router"
)

type memUserRepo struct {
	mu      sync.Mutex
	nextID  int64
	byName  map[string]*repo.User
	byID    map[int64]*repo.User
	pingErr error
}

func newMemUserRepo() *memUserRepo {
	hash, _ := bcrypt.GenerateFromPassword([]byte("Student@2026"), 10)
	u := &repo.User{ID: 2, Username: "student1", PasswordHash: string(hash), Role: "user"}
	seedUser := &repo.User{ID: 3, Username: "uninit", PasswordHash: repo.SeedSentinel, Role: "user"}
	return &memUserRepo{
		nextID: 10,
		byName: map[string]*repo.User{"student1": u, "uninit": seedUser},
		byID:   map[int64]*repo.User{2: u, 3: seedUser},
	}
}

func (m *memUserRepo) SeedBootUsers(ctx context.Context) error { return nil }
func (m *memUserRepo) Ping(ctx context.Context) error          { return m.pingErr }
func (m *memUserRepo) CreateUser(ctx context.Context, username, passwordHash, role string) (*repo.User, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.byName[username]; ok {
		return nil, repo.ErrUserExists
	}
	m.nextID++
	u := &repo.User{ID: m.nextID, Username: username, PasswordHash: passwordHash, Role: role}
	m.byName[username] = u
	m.byID[u.ID] = u
	return u, nil
}
func (m *memUserRepo) GetByUsername(ctx context.Context, username string) (*repo.User, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	u, ok := m.byName[username]
	if !ok {
		return nil, repo.ErrUserNotFound
	}
	return u, nil
}
func (m *memUserRepo) GetByID(ctx context.Context, id int64) (*repo.User, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	u, ok := m.byID[id]
	if !ok {
		return nil, repo.ErrUserNotFound
	}
	return u, nil
}

type stubRedisPinger struct{ err error }

func (s *stubRedisPinger) Ping(ctx context.Context) error { return s.err }

type stubDiscovery struct {
	mu      sync.Mutex
	targets map[string]*url.URL
	err     error
}

func (s *stubDiscovery) Register(ctx context.Context) error { return nil }
func (s *stubDiscovery) Deregister() error                  { return nil }
func (s *stubDiscovery) PickInstance(name string) (*url.URL, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.err != nil {
		return nil, s.err
	}
	u, ok := s.targets[name]
	if !ok {
		return nil, discovery.ErrNoHealthyInstances
	}
	cp := *u
	return &cp, nil
}

func decodeEnvelope(t *testing.T, body []byte) response.Envelope {
	t.Helper()
	var env response.Envelope
	if err := json.Unmarshal(body, &env); err != nil {
		t.Fatalf("failed to decode envelope %q: %v", string(body), err)
	}
	return env
}

func setupTestRouter(t *testing.T, problemURL, aiURL string, users repo.UserRepository, rdb *stubRedisPinger) (http.Handler, *auth.Manager, *stubDiscovery) {
	t.Helper()
	cfg := config.Config{
		ServicePort:         8080,
		JWTSecret:           "unit-test-secret",
		JWTExpireHours:      24,
		RateLimitSubmitPerM: 2,
		RateLimitAIPerM:     20,
	}
	targets := map[string]*url.URL{}
	if problemURL != "" {
		u, _ := url.Parse(problemURL)
		targets["problem-submission"] = u
	}
	if aiURL != "" {
		u, _ := url.Parse(aiURL)
		targets["ai-agent"] = u
	}
	disc := &stubDiscovery{targets: targets}
	jwtMgr := auth.NewManager(cfg.JWTSecret, cfg.JWTExpireHours)
	limiter := middleware.NewRedisRateLimiter(nil)
	r := router.New(router.Dependencies{
		Config:      cfg,
		Users:       users,
		RedisPinger: rdb,
		JWTManager:  jwtMgr,
		Limiter:     limiter,
		Discovery:   disc,
	})
	return r, jwtMgr, disc
}

func TestNormalizeNamespace(t *testing.T) {
	if got := config.NormalizeNamespace("public"); got != "" {
		t.Fatalf("expected empty namespace for 'public', got %q", got)
	}
	if got := config.NormalizeNamespace("PUBLIC"); got != "" {
		t.Fatalf("expected empty namespace for 'PUBLIC', got %q", got)
	}
	if got := config.NormalizeNamespace("dev"); got != "dev" {
		t.Fatalf("expected 'dev', got %q", got)
	}
}

func TestAuthRegisterLoginMe(t *testing.T) {
	users := newMemUserRepo()
	h, _, _ := setupTestRouter(t, "", "", users, &stubRedisPinger{})

	// 1. Password > 72 bytes rejected with 40001
	longPass := strings.Repeat("a", 73)
	req := httptest.NewRequest(http.MethodPost, "/api/v1/auth/register", strings.NewReader(`{"username":"alice","password":"`+longPass+`"}`))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeValidation {
		t.Fatalf("expected 400/40001 for >72 byte password, got %d %s", w.Code, w.Body.String())
	}

	// 2. Duplicate username rejected with 40901
	req = httptest.NewRequest(http.MethodPost, "/api/v1/auth/register", strings.NewReader(`{"username":"student1","password":"Password123"}`))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusConflict || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeConflict {
		t.Fatalf("expected 409/40901, got %d %s", w.Code, w.Body.String())
	}

	// 3. Valid registration -> 201
	req = httptest.NewRequest(http.MethodPost, "/api/v1/auth/register", strings.NewReader(`{"username":"alice","password":"Password123"}`))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusCreated || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeOK {
		t.Fatalf("expected 201/0, got %d %s", w.Code, w.Body.String())
	}

	// 4. Uninitialized sentinel account rejected -> 40101
	req = httptest.NewRequest(http.MethodPost, "/api/v1/auth/login", strings.NewReader(`{"username":"uninit","password":"__SEED_ON_BOOT__"}`))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeUnauthorized {
		t.Fatalf("expected 401/40101 for sentinel, got %d %s", w.Code, w.Body.String())
	}

	// 5. Wrong password -> 40101
	req = httptest.NewRequest(http.MethodPost, "/api/v1/auth/login", strings.NewReader(`{"username":"alice","password":"WrongPassword"}`))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeUnauthorized {
		t.Fatalf("expected 401/40101, got %d %s", w.Code, w.Body.String())
	}

	// 6. Valid login -> 200 with JWT, then /me -> 200
	req = httptest.NewRequest(http.MethodPost, "/api/v1/auth/login", strings.NewReader(`{"username":"alice","password":"Password123"}`))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 login, got %d %s", w.Code, w.Body.String())
	}
	env := decodeEnvelope(t, w.Body.Bytes())
	dataMap := env.Data.(map[string]interface{})
	tok := dataMap["token"].(string)

	req = httptest.NewRequest(http.MethodGet, "/api/v1/auth/me", nil)
	req.Header.Set("Authorization", "Bearer "+tok)
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 /me, got %d %s", w.Code, w.Body.String())
	}
	meEnv := decodeEnvelope(t, w.Body.Bytes())
	meData := meEnv.Data.(map[string]interface{})
	if meData["username"] != "alice" || meData["role"] != "user" {
		t.Fatalf("unexpected /me data: %#v", meData)
	}
}

func TestSecurityHeaderSanitizationInternalBlockAndMethodAllowlist(t *testing.T) {
	var seenUserID, seenInternalToken string
	downstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenUserID = r.Header.Get("X-User-Id")
		seenInternalToken = r.Header.Get("X-Internal-Token")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"code":0,"message":"ok","data":{"items":[]},"request_id":"1"}`))
	}))
	defer downstream.Close()

	h, jwtMgr, _ := setupTestRouter(t, downstream.URL, "", newMemUserRepo(), &stubRedisPinger{})

	// 1. Public GET /api/v1/problems strips spoofed headers
	req := httptest.NewRequest(http.MethodGet, "/api/v1/problems", nil)
	req.Header.Set("X-User-Id", "999")
	req.Header.Set("X-User-Role", "admin")
	req.Header.Set("X-Internal-Token", "forged")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 on public problems, got %d", w.Code)
	}
	if seenUserID != "" || seenInternalToken != "" {
		t.Fatalf("spoofed headers leaked downstream: user=%q token=%q", seenUserID, seenInternalToken)
	}

	// 2. POST /api/v1/problems MUST require JWT (strict Method+Path matching)
	req = httptest.NewRequest(http.MethodPost, "/api/v1/problems", strings.NewReader(`{}`))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeUnauthorized {
		t.Fatalf("expected 401/40101 on unauthenticated POST /problems, got %d", w.Code)
	}

	// 3. /internal/* blocked with 403/40301 even with valid JWT
	tok, _ := jwtMgr.Generate(1, "admin", "admin")
	req = httptest.NewRequest(http.MethodGet, "/internal/v1/problems/1/testcases", nil)
	req.Header.Set("Authorization", "Bearer "+tok)
	w = httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusForbidden || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeForbidden {
		t.Fatalf("expected 403/40301 on /internal/*, got %d %s", w.Code, w.Body.String())
	}
}

func TestRateLimiter(t *testing.T) {
	downstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusAccepted)
		_, _ = w.Write([]byte(`{"code":0,"message":"accepted","data":{"submission_id":1,"status":"PENDING"},"request_id":"1"}`))
	}))
	defer downstream.Close()

	h, jwtMgr, _ := setupTestRouter(t, downstream.URL, "", newMemUserRepo(), &stubRedisPinger{})
	tok, _ := jwtMgr.Generate(2, "student1", "user")

	// Config limit for submit is 2 per minute -> 3rd call must be 429/42901
	for i := 1; i <= 3; i++ {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/submissions", strings.NewReader(`{"problem_id":1,"language":"python","code":"print(1)"}`))
		req.Header.Set("Authorization", "Bearer "+tok)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if i <= 2 && w.Code != http.StatusAccepted {
			t.Fatalf("call %d expected 202, got %d", i, w.Code)
		}
		if i == 3 {
			if w.Code != http.StatusTooManyRequests || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeRateLimited {
				t.Fatalf("3rd call expected 429/42901, got %d %s", w.Code, w.Body.String())
			}
		}
	}
}

func TestCircuitBreaker4xxIgnoredAnd5xxTrips(t *testing.T) {
	var hits atomic.Int32
	var force5xx atomic.Bool

	aiDownstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if force5xx.Load() {
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte(`{"code":50001,"message":"boom"}`))
			return
		}
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"code":40401,"message":"not found"}`))
	}))
	defer aiDownstream.Close()

	h, jwtMgr, _ := setupTestRouter(t, "", aiDownstream.URL, newMemUserRepo(), &stubRedisPinger{})
	tok, _ := jwtMgr.Generate(2, "student1", "user")

	// 1. Five consecutive 404 responses must NOT trip circuit breaker
	for i := 0; i < 5; i++ {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/ai/diagnose", strings.NewReader(`{"submission_id":1}`))
		req.Header.Set("Authorization", "Bearer "+tok)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != http.StatusNotFound {
			t.Fatalf("expected 404 passthrough on attempt %d, got %d", i, w.Code)
		}
	}
	if hits.Load() != 5 {
		t.Fatalf("expected 5 hits on 4xx, got %d", hits.Load())
	}

	// 2. Three consecutive 500 responses trip the breaker; 4th request fails fast with 50301 without hitting downstream
	force5xx.Store(true)
	for i := 0; i < 3; i++ {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/ai/diagnose", strings.NewReader(`{"submission_id":1}`))
		req.Header.Set("Authorization", "Bearer "+tok)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != http.StatusInternalServerError {
			t.Fatalf("expected 500 during trip window, got %d", w.Code)
		}
	}
	req := httptest.NewRequest(http.MethodPost, "/api/v1/ai/diagnose", strings.NewReader(`{"submission_id":1}`))
	req.Header.Set("Authorization", "Bearer "+tok)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusServiceUnavailable || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeCircuitOpen {
		t.Fatalf("expected 503/50301 when circuit open, got %d %s", w.Code, w.Body.String())
	}
	if hits.Load() != 8 {
		t.Fatalf("circuit open should skip downstream, hits=%d", hits.Load())
	}
}

func TestCircuitBreakerTransportFailureReturns50301(t *testing.T) {
	h, jwtMgr, disc := setupTestRouter(t, "", "", newMemUserRepo(), &stubRedisPinger{})
	disc.err = errors.New("no healthy instances")
	tok, _ := jwtMgr.Generate(2, "student1", "user")

	req := httptest.NewRequest(http.MethodPost, "/api/v1/ai/diagnose", strings.NewReader(`{"submission_id":1}`))
	req.Header.Set("Authorization", "Bearer "+tok)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)
	if w.Code != http.StatusServiceUnavailable || decodeEnvelope(t, w.Body.Bytes()).Code != response.CodeCircuitOpen {
		t.Fatalf("expected 503/50301 on discovery error, got %d %s", w.Code, w.Body.String())
	}
}

func TestSSEProxyStripsAcceptEncodingAndInjectsHeaders(t *testing.T) {
	var seenAcceptEnc, seenUserID, seenRole string
	aiServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenAcceptEnc = r.Header.Get("Accept-Encoding")
		seenUserID = r.Header.Get("X-User-Id")
		seenRole = r.Header.Get("X-User-Role")
		w.Header().Set("Content-Type", "text/event-stream")
		w.WriteHeader(http.StatusOK)
		flusher, _ := w.(http.Flusher)
		_, _ = io.WriteString(w, "event: token\ndata: {\"content\":\"hi\"}\n\n")
		if flusher != nil {
			flusher.Flush()
		}
	}))
	defer aiServer.Close()

	h, jwtMgr, _ := setupTestRouter(t, "", aiServer.URL, newMemUserRepo(), &stubRedisPinger{})
	tok, _ := jwtMgr.Generate(42, "tester", "user")

	req := httptest.NewRequest(http.MethodPost, "/api/v1/ai/diagnose", bytes.NewBufferString(`{"submission_id":1001,"stream":true}`))
	req.Header.Set("Authorization", "Bearer "+tok)
	req.Header.Set("Accept-Encoding", "gzip, deflate")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 SSE, got %d %s", w.Code, w.Body.String())
	}
	if seenAcceptEnc != "" {
		t.Fatalf("expected Accept-Encoding stripped for SSE, got %q", seenAcceptEnc)
	}
	if seenUserID != "42" || seenRole != "user" {
		t.Fatalf("expected injected identity headers, got uid=%q role=%q", seenUserID, seenRole)
	}
	if !strings.Contains(w.Body.String(), "event: token") {
		t.Fatalf("expected SSE body, got %q", w.Body.String())
	}
}

func TestHealthAndMetrics(t *testing.T) {
	users := newMemUserRepo()
	rdb := &stubRedisPinger{}
	h, _, _ := setupTestRouter(t, "", "", users, rdb)

	// 1. Both healthy -> 200 ok
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/health", nil))
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), `"status":"ok"`) {
		t.Fatalf("expected 200 ok, got %d %s", w.Code, w.Body.String())
	}

	// 2. Redis down -> 200 degraded
	rdb.err = errors.New("redis timeout")
	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/health", nil))
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), `"status":"degraded"`) {
		t.Fatalf("expected 200 degraded, got %d %s", w.Code, w.Body.String())
	}

	// 3. OpenGauss down -> 503 down
	users.pingErr = errors.New("db down")
	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/health", nil))
	if w.Code != http.StatusServiceUnavailable || !strings.Contains(w.Body.String(), `"status":"down"`) {
		t.Fatalf("expected 503 down, got %d %s", w.Code, w.Body.String())
	}

	// 4. Metrics endpoint contains required metric names
	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/metrics", nil))
	body := w.Body.String()
	if w.Code != http.StatusOK || !strings.Contains(body, "http_requests_total") || !strings.Contains(body, "http_request_duration_seconds") {
		t.Fatalf("metrics missing expected series: code=%d", w.Code)
	}
}

func TestAdminProblemRoutesRequireJWTAndInjectIdentity(t *testing.T) {
	var seenMethod, seenPath, seenUID, seenRole string
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenMethod = r.Method
		seenPath = r.URL.Path
		seenUID = r.Header.Get("X-User-Id")
		seenRole = r.Header.Get("X-User-Role")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"code":0,"message":"ok","data":{"id":1},"request_id":"req"}`))
	}))
	defer upstream.Close()

	h, jwtMgr, _ := setupTestRouter(t, upstream.URL, "", newMemUserRepo(), &stubRedisPinger{})

	for _, tc := range []struct{ method, path string }{
		{http.MethodGet, "/api/v1/problems/1/admin"},
		{http.MethodPut, "/api/v1/problems/1"},
	} {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(tc.method, tc.path, strings.NewReader(`{}`))
		h.ServeHTTP(w, req)
		if w.Code != http.StatusUnauthorized {
			t.Fatalf("%s %s without JWT: got %d, want 401", tc.method, tc.path, w.Code)
		}
	}

	adminToken, err := jwtMgr.Generate(1, "admin", "admin")
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ method, path string }{
		{http.MethodGet, "/api/v1/problems/1/admin"},
		{http.MethodPut, "/api/v1/problems/1"},
	} {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(tc.method, tc.path, strings.NewReader(`{}`))
		req.Header.Set("Authorization", "Bearer "+adminToken)
		req.Header.Set("X-User-Role", "spoofed")
		h.ServeHTTP(w, req)
		if w.Code != http.StatusOK || seenMethod != tc.method || seenPath != tc.path || seenUID != "1" || seenRole != "admin" {
			t.Fatalf("%s %s with JWT: code=%d method=%s path=%s uid=%s role=%s",
				tc.method, tc.path, w.Code, seenMethod, seenPath, seenUID, seenRole)
		}
	}
}

func TestAIModelsRouteRequiresJWTAndProxiesToAIAgent(t *testing.T) {
	var seenPath, seenUID string
	aiServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenPath = r.URL.Path
		seenUID = r.Header.Get("X-User-Id")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"code":0,"message":"ok","data":{"default_provider":"deepseek","models":[]},"request_id":"req"}`))
	}))
	defer aiServer.Close()

	h, jwtMgr, _ := setupTestRouter(t, "", aiServer.URL, newMemUserRepo(), &stubRedisPinger{})

	w := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/api/v1/ai/models", nil)
	h.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("GET /api/v1/ai/models without JWT: got %d, want 401", w.Code)
	}

	tok, err := jwtMgr.Generate(2, "student1", "user")
	if err != nil {
		t.Fatal(err)
	}
	w = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodGet, "/api/v1/ai/models", nil)
	req.Header.Set("Authorization", "Bearer "+tok)
	h.ServeHTTP(w, req)
	if w.Code != http.StatusOK || seenPath != "/api/v1/ai/models" || seenUID != "2" {
		t.Fatalf("GET /api/v1/ai/models with JWT: code=%d path=%s uid=%s body=%s", w.Code, seenPath, seenUID, w.Body.String())
	}
}
