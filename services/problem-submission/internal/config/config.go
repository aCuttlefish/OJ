package config

import (
	"errors"
	"fmt"
	"math"
	"net"
	"net/url"
	"os"
	"strconv"
	"strings"

	"oj-microservices/problem-submission/internal/discovery"
)

type Config struct {
	Port         int
	Token        string
	MaxCodeBytes int
	CacheEnabled bool
	Mode         string
	Discovery    discovery.Config

	DSN           string
	RedisAddr     string
	RedisPassword string
	RedisDB       int
	RabbitURL     string
	Exchange      string
	Queue         string
	RoutingKey    string
}

func env(key, fallback string) string {
	if value := strings.TrimSpace(os.Getenv(key)); value != "" {
		return value
	}
	return fallback
}

// Load validates the process environment before starting any connection retries.
func Load() (Config, error) {
	var invalid []error
	required := func(key string) string {
		value := os.Getenv(key)
		if strings.TrimSpace(value) == "" {
			invalid = append(invalid, fmt.Errorf("%s must be set", key))
		}
		return value
	}
	number := func(key string, fallback, min, max int) int {
		n, err := strconv.Atoi(env(key, strconv.Itoa(fallback)))
		if err != nil || n < min || n > max {
			invalid = append(invalid, fmt.Errorf("%s must be an integer in [%d, %d]", key, min, max))
		}
		return n
	}
	enabled := func(key string) bool {
		switch strings.ToLower(env(key, "true")) {
		case "true":
			return true
		case "false":
			return false
		default:
			invalid = append(invalid, fmt.Errorf("%s must be true or false", key))
			return false
		}
	}
	address := func(prefix, host string, port int) string {
		return net.JoinHostPort(env(prefix+"_HOST", host), strconv.Itoa(number(prefix+"_PORT", port, 1, 65535)))
	}

	db := url.URL{
		Scheme:   "postgres",
		User:     url.UserPassword(env("OPENGAUSS_USER", "oj_user"), required("OPENGAUSS_PASSWORD")),
		Host:     address("OPENGAUSS", "opengauss", 5432),
		Path:     "/" + env("OPENGAUSS_DB", "oj_db"),
		RawQuery: "sslmode=disable&connect_timeout=3",
	}
	vhost := env("RABBITMQ_VHOST", "/")
	broker := url.URL{
		Scheme:  "amqp",
		User:    url.UserPassword(env("RABBITMQ_USER", "oj_mq"), required("RABBITMQ_PASSWORD")),
		Host:    address("RABBITMQ", "rabbitmq", 5672),
		Path:    "/" + vhost,
		RawPath: "/" + url.PathEscape(vhost),
	}
	port := number("SERVICE_PORT", 8081, 1, 65535)
	cfg := Config{
		Port:         port,
		Token:        strings.TrimSpace(required("INTERNAL_API_TOKEN")),
		MaxCodeBytes: number("JUDGE_MAX_CODE_BYTES", 65536, 1, math.MaxInt),
		CacheEnabled: enabled("CACHE_ENABLED"),
		Mode:         strings.ToLower(env("DISCOVERY_MODE", "nacos")),
		Discovery: discovery.Config{
			Addr:       env("NACOS_ADDR", "nacos:8848"),
			Namespace:  env("NACOS_NAMESPACE", ""),
			Group:      env("NACOS_GROUP", "DEFAULT_GROUP"),
			RegisterIP: env("REGISTER_IP", ""),
			Port:       port,
			Deregister: enabled("NACOS_DEREGISTER_ON_EXIT"),
		},
		DSN:           db.String(),
		RedisAddr:     address("REDIS", "redis", 6379),
		RedisPassword: os.Getenv("REDIS_PASSWORD"),
		RedisDB:       number("REDIS_DB", 0, 0, math.MaxInt),
		RabbitURL:     broker.String(),
		Exchange:      env("RABBITMQ_EXCHANGE", "oj.judge.exchange"),
		Queue:         env("RABBITMQ_QUEUE", "oj.judge.queue"),
		RoutingKey:    env("RABBITMQ_ROUTING_KEY", "judge.task"),
	}
	if cfg.Mode != "nacos" && cfg.Mode != "static" {
		invalid = append(invalid, errors.New("DISCOVERY_MODE must be nacos or static"))
	}
	if len(invalid) > 0 {
		return Config{}, errors.Join(invalid...)
	}
	return cfg, nil
}
