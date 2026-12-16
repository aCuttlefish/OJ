package config

import (
	"os"
	"strconv"
	"strings"
)

// Config holds all runtime settings for gateway-auth.
type Config struct {
	AppEnv               string
	ServiceName          string
	ServicePort          int
	DiscoveryMode        string
	NacosAddr            string
	NacosNamespace       string
	NacosGroup           string
	NacosDeregisterExit  bool
	RegisterIP           string
	OpenGaussHost        string
	OpenGaussPort        int
	OpenGaussDB          string
	OpenGaussUser        string
	OpenGaussPassword    string
	RedisHost            string
	RedisPort            int
	RedisPassword        string
	RedisDB              int
	JWTSecret            string
	JWTExpireHours       int
	RateLimitSubmitPerM  int
	RateLimitAIPerM      int
	ProblemServiceURL    string
	AIAgentServiceURL    string
}

// Load reads environment variables with frozen defaults.
func Load() Config {
	return Config{
		AppEnv:               getEnv("APP_ENV", "docker"),
		ServiceName:          getEnv("SERVICE_NAME", "gateway-auth"),
		ServicePort:          getEnvInt("SERVICE_PORT", 8080),
		DiscoveryMode:        strings.ToLower(getEnv("DISCOVERY_MODE", "nacos")),
		NacosAddr:            getEnv("NACOS_ADDR", "nacos:8848"),
		NacosNamespace:       NormalizeNamespace(os.Getenv("NACOS_NAMESPACE")),
		NacosGroup:           getEnv("NACOS_GROUP", "DEFAULT_GROUP"),
		NacosDeregisterExit:  strings.ToLower(getEnv("NACOS_DEREGISTER_ON_EXIT", "true")) != "false",
		RegisterIP:           strings.TrimSpace(os.Getenv("REGISTER_IP")),
		OpenGaussHost:        getEnv("OPENGAUSS_HOST", "opengauss"),
		OpenGaussPort:        getEnvInt("OPENGAUSS_PORT", 5432),
		OpenGaussDB:          getEnv("OPENGAUSS_DB", "oj_db"),
		OpenGaussUser:        getEnv("OPENGAUSS_USER", "oj_user"),
		OpenGaussPassword:    getEnv("OPENGAUSS_PASSWORD", "OjPass@2026"),
		RedisHost:            getEnv("REDIS_HOST", "redis"),
		RedisPort:            getEnvInt("REDIS_PORT", 6379),
		RedisPassword:        os.Getenv("REDIS_PASSWORD"),
		RedisDB:              getEnvInt("REDIS_DB", 0),
		JWTSecret:            getEnv("JWT_SECRET", "replace-with-strong-jwt-secret-key-2026"),
		JWTExpireHours:       getEnvInt("JWT_EXPIRE_HOURS", 24),
		RateLimitSubmitPerM:  getEnvInt("RATE_LIMIT_SUBMIT_PER_MIN", 20),
		RateLimitAIPerM:      getEnvInt("RATE_LIMIT_AI_PER_MIN", 10),
		ProblemServiceURL:    strings.TrimRight(getEnv("PROBLEM_SERVICE_URL", "http://problem-submission:8081"), "/"),
		AIAgentServiceURL:    strings.TrimRight(getEnv("AI_AGENT_SERVICE_URL", "http://ai-agent:8082"), "/"),
	}
}

// NormalizeNamespace maps Nacos display name "public" to real empty namespaceId "".
func NormalizeNamespace(ns string) string {
	trimmed := strings.TrimSpace(ns)
	if strings.EqualFold(trimmed, "public") {
		return ""
	}
	return trimmed
}

func getEnv(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func getEnvInt(key string, fallback int) int {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil || n <= 0 {
		return fallback
	}
	return n
}
