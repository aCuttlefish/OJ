package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"github.com/gin-gonic/gin"
	_ "github.com/lib/pq"
	"github.com/redis/go-redis/v9"

	"oj-microservices/problem-submission/internal/api"
	"oj-microservices/problem-submission/internal/config"
	"oj-microservices/problem-submission/internal/discovery"
	"oj-microservices/problem-submission/internal/mq"
	"oj-microservices/problem-submission/internal/repo"
	"oj-microservices/problem-submission/internal/service"
)

func main() {
	if err := run(); err != nil {
		slog.Error("problem-submission stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	cfg, err := config.Load()
	if err != nil {
		return err
	}
	db, err := sql.Open("postgres", cfg.DSN)
	if err != nil {
		return err
	}
	defer db.Close()
	db.SetMaxOpenConns(20)
	db.SetMaxIdleConns(5)
	db.SetConnMaxLifetime(30 * time.Minute)
	cache := redis.NewClient(&redis.Options{
		Addr: cfg.RedisAddr, Password: cfg.RedisPassword, DB: cfg.RedisDB,
		DialTimeout: 300 * time.Millisecond, ReadTimeout: 300 * time.Millisecond,
		WriteTimeout: 300 * time.Millisecond, MaxRetries: -1, ContextTimeoutEnabled: true,
	})
	defer cache.Close()
	publisher := mq.New(cfg.RabbitURL, cfg.Exchange, cfg.Queue, cfg.RoutingKey)
	store := service.New(repo.New(db), cache, publisher, cfg.CacheEnabled)
	pingRedis := func(ctx context.Context) error { return cache.Ping(ctx).Err() }
	health := func(ctx context.Context) map[string]string {
		deps := map[string]string{"opengauss": "down", "redis": "down", "rabbitmq": "down"}
		if publisher.Ready() {
			deps["rabbitmq"] = "ok"
		}
		if db.PingContext(ctx) == nil {
			deps["opengauss"] = "ok"
		}
		if pingRedis(ctx) == nil {
			deps["redis"] = "ok"
		}
		return deps
	}

	gin.SetMode(gin.ReleaseMode)
	srv := http.Server{
		Handler:           api.New(store, cfg.Token, cfg.MaxCodeBytes, health),
		ReadHeaderTimeout: 3 * time.Second, ReadTimeout: 10 * time.Second,
		WriteTimeout: 15 * time.Second, IdleTimeout: 60 * time.Second,
	}
	listener, err := net.Listen("tcp", fmt.Sprintf(":%d", cfg.Port))
	if err != nil {
		return err
	}

	signals, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	// Keep the publisher alive while Shutdown drains in-flight submissions.
	workers, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	start := func(f func()) {
		wg.Add(1)
		go func() { defer wg.Done(); f() }()
	}
	defer func() { cancel(); wg.Wait() }()
	start(func() { publisher.Run(workers) })
	start(func() { warmup(workers, "opengauss", db.PingContext) })
	start(func() { warmup(workers, "redis", pingRedis) })
	start(func() { store.RunStaleSweeper(workers, time.Minute, 5*time.Minute) })
	if cfg.Mode == "nacos" {
		start(func() { discovery.Run(signals, cfg.Discovery) })
	}
	done := make(chan error, 1)
	go func() { done <- srv.Serve(listener) }()
	slog.Info("problem-submission listening", "port", cfg.Port, "discovery", cfg.Mode, "cache", cfg.CacheEnabled)
	select {
	case err := <-done:
		stop()
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return err
	case <-signals.Done():
		ctx, finish := context.WithTimeout(context.Background(), 10*time.Second)
		defer finish()
		return srv.Shutdown(ctx)
	}
}

// The endpoints stay available for dependency probes during Compose startup.
// After the first connection both client pools reconnect on demand.
func warmup(ctx context.Context, name string, ping func(context.Context) error) {
	for ctx.Err() == nil {
		check, cancel := context.WithTimeout(ctx, 3*time.Second)
		err := ping(check)
		cancel()
		if err == nil {
			return
		}
		slog.Warn("dependency unavailable, retrying", "dependency", name, "error", err)
		select {
		case <-ctx.Done():
			return
		case <-time.After(2 * time.Second):
		}
	}
}
