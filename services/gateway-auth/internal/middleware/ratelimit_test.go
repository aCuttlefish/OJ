package middleware

import (
	"context"
	"testing"
	"time"
)

func TestSlidingWindowPreventsBoundaryBurst(t *testing.T) {
	now := time.Unix(1000, 0)
	limiter := NewRedisRateLimiter(nil)
	limiter.nowFunc = func() time.Time { return now }

	ctx := context.Background()
	// Two requests near end of first minute (t=50s).
	now = time.Unix(1050, 0)
	for i := 0; i < 2; i++ {
		ok, err := limiter.Allow(ctx, 7, "submit", 2)
		if err != nil || !ok {
			t.Fatalf("req %d at t=50s: ok=%v err=%v", i+1, ok, err)
		}
	}

	// 11s later (t=61s, crossing minute boundary): window [1s, 61s] still holds 2 -> blocked.
	now = time.Unix(1061, 0)
	if ok, err := limiter.Allow(ctx, 7, "submit", 2); err != nil || ok {
		t.Fatalf("expected blocked at t=61s (sliding window), got ok=%v err=%v", ok, err)
	}

	// Different user is isolated.
	if ok, err := limiter.Allow(ctx, 8, "submit", 2); err != nil || !ok {
		t.Fatalf("expected user 8 allowed, got ok=%v err=%v", ok, err)
	}

	// At t=111s, t=50s entries have fallen out of the 60s window -> allowed again.
	now = time.Unix(1111, 0)
	if ok, err := limiter.Allow(ctx, 7, "submit", 2); err != nil || !ok {
		t.Fatalf("expected allowed at t=111s after expiry, got ok=%v err=%v", ok, err)
	}
}
