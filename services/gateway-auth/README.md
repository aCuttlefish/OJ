# Gateway & Auth Service (`services/gateway-auth`)

统一 API 网关与用户认证服务，基于 **Go 1.22 + Gin** 构建，容器内固定监听 `SERVICE_PORT=8080`。

## 核心功能

- **用户认证与鉴权**：提供 `/api/v1/auth/register`、`login`、`me`，使用 bcrypt 存储密码，签发与校验 HS256 JWT（`sub` 为 `int64`）；启动时自动将预置账号的初始占位密码替换为 bcrypt 哈希。
- **入口安全隔离**：按 `RequestID -> Metrics -> HeaderSanitizer -> BlockInternal -> JWTAuth -> RateLimit` 顺序执行中间件，清洗外部伪造的 `X-User-Id`、`X-User-Role` 与 `X-Internal-Token`，并直接拦截所有发往 `/internal/*` 的公网请求（返回 HTTP `403` + `40301`）。
- **限流**：基于 Redis Lua 脚本实现 60 秒滑动窗口用户级限流（代码提交与 AI 诊断独立配额）；Redis 异常时自动降级为本地内存窗口。
- **服务发现与熔断代理**：通过 Nacos v2 gRPC（支持 `DISCOVERY_MODE=static` 静态直连）发现下游实例；为 `problem-submission` 与 `ai-agent` 维护独立连接池（`MaxIdleConnsPerHost: 100`）和 `gobreaker.TwoStepCircuitBreaker` 熔断器（`ai-agent` 探测只需收到正常响应头即恢复，避免长 SSE 流阻塞半开探测）。
- **SSE 流式透传**：代理 `/api/v1/ai/diagnose` 时设置 `FlushInterval: -1`、关闭 gzip 压缩缓冲，并仅设 `ResponseHeaderTimeout: 60s`，保障流式响应低延迟输出且不被总请求超时截断。

## 目录结构

```text
services/gateway-auth/
├── cmd/server/
│   └── main.go                  # 启动入口：连接 OpenGauss/Redis/Nacos、注册实例与优雅退出
├── internal/
│   ├── auth/jwt.go              # HS256 JWT 签发与验签
│   ├── config/config.go         # 环境变量解析与 Nacos namespace 规范化
│   ├── discovery/discovery.go   # Nacos v2 gRPC 注册/发现（支持 static 回退）
│   ├── handler/
│   │   ├── auth_handler.go      # 注册、登录、个人信息接口
│   │   └── health_handler.go    # /health 扁平 JSON 健康检查（ok / degraded / down）
│   ├── middleware/
│   │   ├── metrics.go           # Prometheus 指标（路由模板化标签）
│   │   ├── ratelimit.go         # Redis Lua 滑动窗口限流与本地内存降级
│   │   ├── ratelimit_test.go    # 限流单元测试
│   │   ├── request_id.go        # X-Request-Id 生成与透传
│   │   └── security.go          # Header 清洗、/internal/* 拦截与 JWT 校验
│   ├── proxy/proxy.go           # 反向代理、连接池、熔断器与 SSE 透传
│   ├── repo/user_repo.go        # OpenGauss users 表访问与预置账号初始化
│   ├── response/envelope.go     # 统一 JSON 响应信封与错误码常量
│   └── router/
│       ├── router.go            # Gin 路由与中间件装配
│       └── router_test.go       # 鉴权、Header 清洗、熔断、SSE 与健康检查测试
├── Dockerfile                   # golang:1.22-alpine -> alpine:3.19 多阶段构建（非 root 运行）
├── go.mod / go.sum              # Go 模块依赖
└── README.md
```

## 本地测试与构建

```bash
# 运行全部单元测试（10 个 Go 测试函数，使用 Mock 依赖，无需外部中间件）
go test -v ./...

# 本机未安装 Go 时可用容器运行
docker run --rm -v "${PWD}:/app" -w /app -e GOPROXY=https://goproxy.cn,direct golang:1.22-alpine go test -v ./...

# 构建镜像
docker build -t oj-gateway-auth:test .
```

## 相关文档

- [接口与消息契约](../../docs/03-api-contract.md)
- [软件详细设计](../../docs/06-detailed-design.md)
