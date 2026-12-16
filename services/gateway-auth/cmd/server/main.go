package main

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/redis/go-redis/v9"

	"oj-microservices/gateway-auth/internal/auth"
	"oj-microservices/gateway-auth/internal/config"
	"oj-microservices/gateway-auth/internal/discovery"
	"oj-microservices/gateway-auth/internal/middleware"
	"oj-microservices/gateway-auth/internal/repo"
	"oj-microservices/gateway-auth/internal/router"
)

type redisHealthPinger struct {
	client *redis.Client
}

func (p *redisHealthPinger) Ping(ctx context.Context) error {
	return p.client.Ping(ctx).Err()
}

func main() {
	cfg := config.Load()

	// 1. OpenGauss with startup retry (handles parallel Compose cold start)
	db, err := repo.OpenDB(cfg.OpenGaussHost, cfg.OpenGaussPort, cfg.OpenGaussDB, cfg.OpenGaussUser, cfg.OpenGaussPassword)
	if err != nil {
		log.Fatalf("[gateway-auth] open db config error: %v", err)
	}
	defer db.Close()

	userRepo := repo.NewOpenGaussUserRepo(db)
	retryUntilReady("opengauss", 30, 2*time.Second, func() error {
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		if err := userRepo.Ping(ctx); err != nil {
			return err
		}
		return userRepo.SeedBootUsers(ctx)
	})

	// 2. Redis (degradable if temporarily unavailable)
	rdb := redis.NewClient(&redis.Options{
		Addr:     fmt.Sprintf("%s:%d", cfg.RedisHost, cfg.RedisPort),
		Password: cfg.RedisPassword,
		DB:       cfg.RedisDB,
	})
	defer rdb.Close()
	if err := rdb.Ping(context.Background()).Err(); err != nil {
		log.Printf("[gateway-auth] warning: redis ping failed on boot (degraded mode): %v", err)
	}

	// 3. Discovery (Nacos with startup retry, or Static fallback)
	var disc discovery.ServiceDiscovery
	if cfg.DiscoveryMode == "static" {
		disc, err = discovery.NewStaticDiscovery(cfg.ProblemServiceURL, cfg.AIAgentServiceURL)
		if err != nil {
			log.Fatalf("[gateway-auth] static discovery error: %v", err)
		}
	} else {
		var nacosDisc *discovery.NacosDiscovery
		retryUntilReady("nacos-init", 30, 2*time.Second, func() error {
			nacosDisc, err = discovery.NewNacosDiscovery(cfg)
			if err != nil {
				return err
			}
			return nacosDisc.Register(context.Background())
		})
		disc = nacosDisc
	}

	jwtMgr := auth.NewManager(cfg.JWTSecret, cfg.JWTExpireHours)
	limiter := middleware.NewRedisRateLimiter(rdb)

	engine := router.New(router.Dependencies{
		Config:      cfg,
		Users:       userRepo,
		RedisPinger: &redisHealthPinger{client: rdb},
		JWTManager:  jwtMgr,
		Limiter:     limiter,
		Discovery:   disc,
	})

	srv := &http.Server{
		Addr:    fmt.Sprintf(":%d", cfg.ServicePort),
		Handler: engine,
	}

	go func() {
		log.Printf("[gateway-auth] listening on :%d (discovery=%s)", cfg.ServicePort, cfg.DiscoveryMode)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("[gateway-auth] server listen error: %v", err)
		}
	}()

	quit := make(chan os.Signal, 1)
	signal.Notify(quit, syscall.SIGINT, syscall.SIGTERM)
	<-quit

	log.Println("[gateway-auth] shutting down...")
	if err := disc.Deregister(); err != nil {
		log.Printf("[gateway-auth] nacos deregister error: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := srv.Shutdown(ctx); err != nil {
		log.Printf("[gateway-auth] server shutdown error: %v", err)
	}
}

func retryUntilReady(name string, maxAttempts int, interval time.Duration, fn func() error) {
	for i := 1; i <= maxAttempts; i++ {
		if err := fn(); err != nil {
			log.Printf("[gateway-auth] waiting for %s (%d/%d): %v", name, i, maxAttempts, err)
			if i == maxAttempts {
				log.Fatalf("[gateway-auth] failed to connect to %s after %d attempts: %v", name, maxAttempts, err)
			}
			time.Sleep(interval)
			continue
		}
		log.Printf("[gateway-auth] %s ready", name)
		return
	}
}
