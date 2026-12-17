package config

import (
	"strings"
	"testing"

	"github.com/lib/pq"
	amqp "github.com/rabbitmq/amqp091-go"
)

func testEnv(t *testing.T) {
	t.Helper()
	for _, key := range []string{
		"SERVICE_PORT", "JUDGE_MAX_CODE_BYTES", "CACHE_ENABLED", "DISCOVERY_MODE",
		"NACOS_ADDR", "NACOS_NAMESPACE", "NACOS_GROUP", "REGISTER_IP", "NACOS_DEREGISTER_ON_EXIT",
		"OPENGAUSS_HOST", "OPENGAUSS_PORT", "OPENGAUSS_USER", "OPENGAUSS_DB",
		"REDIS_HOST", "REDIS_PORT", "REDIS_DB", "REDIS_PASSWORD",
		"RABBITMQ_HOST", "RABBITMQ_PORT", "RABBITMQ_USER", "RABBITMQ_VHOST",
		"RABBITMQ_EXCHANGE", "RABBITMQ_QUEUE", "RABBITMQ_ROUTING_KEY",
	} {
		t.Setenv(key, "")
	}
	t.Setenv("INTERNAL_API_TOKEN", "test-token")
	t.Setenv("OPENGAUSS_PASSWORD", "test-db")
	t.Setenv("RABBITMQ_PASSWORD", "test-mq")
}

func TestDefaultsIgnoreHostPortMapping(t *testing.T) {
	testEnv(t)
	t.Setenv("PROBLEM_SERVICE_PORT", "18081")
	cfg, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Port != 8081 || cfg.Discovery.Port != 8081 || cfg.Mode != "nacos" ||
		cfg.Discovery.Addr != "nacos:8848" || cfg.Discovery.Group != "DEFAULT_GROUP" ||
		!cfg.Discovery.Deregister || cfg.Token != "test-token" || cfg.MaxCodeBytes != 65536 {
		t.Fatal("unexpected service defaults")
	}
	if !cfg.CacheEnabled || cfg.RedisAddr != "redis:6379" || cfg.RedisDB != 0 || cfg.RedisPassword != "" {
		t.Fatal("unexpected cache defaults")
	}
	if cfg.Exchange != "oj.judge.exchange" || cfg.Queue != "oj.judge.queue" || cfg.RoutingKey != "judge.task" ||
		cfg.RabbitURL != "amqp://oj_mq:test-mq@rabbitmq:5672/%2F" {
		t.Fatal("unexpected RabbitMQ defaults")
	}
}

func TestLoadOverridesAndEscapedCredentials(t *testing.T) {
	testEnv(t)
	const password = "p@ss/#?:% +"
	for key, value := range map[string]string{
		"SERVICE_PORT": "8181", "DISCOVERY_MODE": "static", "JUDGE_MAX_CODE_BYTES": "4096",
		"NACOS_DEREGISTER_ON_EXIT": "false", "REGISTER_IP": "10.0.0.5",
		"CACHE_ENABLED": "false", "REDIS_HOST": "cache", "REDIS_PORT": "6390",
		"REDIS_DB": "3", "REDIS_PASSWORD": password,
		"OPENGAUSS_HOST": "db", "OPENGAUSS_PORT": "5433", "OPENGAUSS_DB": "test#db",
		"OPENGAUSS_USER": "user@db", "OPENGAUSS_PASSWORD": password,
		"RABBITMQ_HOST": "broker", "RABBITMQ_PORT": "5673", "RABBITMQ_VHOST": "/oj#1",
		"RABBITMQ_USER": "user@mq", "RABBITMQ_PASSWORD": password,
	} {
		t.Setenv(key, value)
	}
	cfg, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Port != 8181 || cfg.Discovery.Port != cfg.Port || cfg.Mode != "static" ||
		cfg.Discovery.Deregister || cfg.Discovery.RegisterIP != "10.0.0.5" || cfg.MaxCodeBytes != 4096 {
		t.Fatal("service overrides ignored")
	}
	if cfg.CacheEnabled || cfg.RedisAddr != "cache:6390" || cfg.RedisDB != 3 || cfg.RedisPassword != password {
		t.Fatal("Redis configuration must remain available for idempotency when caching is disabled")
	}
	dsn, err := pq.ParseURL(cfg.DSN)
	if err != nil {
		t.Fatal(err)
	}
	for _, value := range []string{"host='db'", "port='5433'", "dbname='test#db'", "user='user@db'",
		"password='" + password + "'", "sslmode='disable'", "connect_timeout='3'"} {
		if !strings.Contains(dsn, value) {
			t.Fatalf("lib/pq did not recover %s", value)
		}
	}
	mq, err := amqp.ParseURI(cfg.RabbitURL)
	if err != nil || mq.Username != "user@mq" || mq.Password != password ||
		mq.Vhost != "/oj#1" || mq.Host != "broker" || mq.Port != 5673 {
		t.Fatalf("AMQP URI did not round-trip, err=%v", err)
	}
}

func TestInvalidSettings(t *testing.T) {
	testEnv(t)
	for key, value := range map[string]string{
		"OPENGAUSS_PASSWORD": "", "RABBITMQ_PASSWORD": "", "INTERNAL_API_TOKEN": " ",
		"SERVICE_PORT": "0", "REDIS_PORT": "65536", "REDIS_DB": "-1", "RABBITMQ_PORT": "invalid",
		"JUDGE_MAX_CODE_BYTES": "-1", "DISCOVERY_MODE": "other", "CACHE_ENABLED": "flase",
	} {
		t.Run(key, func(t *testing.T) {
			t.Setenv(key, value)
			_, err := Load()
			if err == nil || !strings.Contains(err.Error(), key) {
				t.Fatalf("expected validation error for %s, got %v", key, err)
			}
		})
	}
}
