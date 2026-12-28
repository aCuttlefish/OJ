package router

import (
	"github.com/gin-gonic/gin"
	"github.com/prometheus/client_golang/prometheus/promhttp"

	"oj-microservices/gateway-auth/internal/auth"
	"oj-microservices/gateway-auth/internal/config"
	"oj-microservices/gateway-auth/internal/discovery"
	"oj-microservices/gateway-auth/internal/handler"
	"oj-microservices/gateway-auth/internal/middleware"
	"oj-microservices/gateway-auth/internal/proxy"
	"oj-microservices/gateway-auth/internal/repo"
)

// Dependencies bundles runtime dependencies for building the gateway Gin engine.
type Dependencies struct {
	Config      config.Config
	Users       repo.UserRepository
	RedisPinger handler.RedisPinger
	JWTManager  *auth.Manager
	Limiter     middleware.RateLimiter
	Discovery   discovery.ServiceDiscovery
}

// New constructs the configured Gin router with frozen middleware ordering.
func New(deps Dependencies) *gin.Engine {
	gin.SetMode(gin.ReleaseMode)
	r := gin.New()
	r.Use(gin.Recovery())

	// 1. RequestID -> 2. Metrics -> 3. HeaderSanitizer -> 4. BlockInternal -> 5. JWTAuth
	r.Use(middleware.RequestID())
	r.Use(middleware.Metrics())
	r.Use(middleware.HeaderSanitizer())
	r.Use(middleware.BlockInternal())
	r.Use(middleware.JWTAuth(deps.JWTManager))

	authH := handler.NewAuthHandler(deps.Users, deps.JWTManager)
	healthH := handler.NewHealthHandler(deps.Users, deps.RedisPinger)

	problemProxy := proxy.NewServiceProxy("problem-submission", deps.Discovery, false)
	aiProxy := proxy.NewServiceProxy("ai-agent", deps.Discovery, true)

	r.GET("/health", healthH.Health)
	r.GET("/metrics", gin.WrapH(promhttp.Handler()))

	v1 := r.Group("/api/v1")
	{
		authGroup := v1.Group("/auth")
		{
			authGroup.POST("/register", authH.Register)
			authGroup.POST("/login", authH.Login)
			authGroup.GET("/me", authH.Me)
		}

		problems := v1.Group("/problems")
		{
			problems.GET("", problemProxy.Handle)
			problems.GET("/:id", problemProxy.Handle)
			problems.GET("/:id/admin", problemProxy.Handle)
			problems.POST("", problemProxy.Handle)
			problems.PUT("/:id", problemProxy.Handle)
		}

		submissions := v1.Group("/submissions")
		{
			submissions.POST("",
				middleware.RateLimit(deps.Limiter, "submit", deps.Config.RateLimitSubmitPerM),
				problemProxy.Handle,
			)
			submissions.GET("", problemProxy.Handle)
			submissions.GET("/:id", problemProxy.Handle)
		}

		ai := v1.Group("/ai")
		{
			ai.GET("/models", aiProxy.Handle)
			ai.POST("/diagnose",
				middleware.RateLimit(deps.Limiter, "ai", deps.Config.RateLimitAIPerM),
				aiProxy.Handle,
			)
		}
	}

	return r
}
