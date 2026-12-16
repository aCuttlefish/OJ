# `gateway-auth` 源码结构文档（用于课程源码结构报告与截图）

## 目录树

```text
services/gateway-auth/
├── cmd/
│   └── server/
│       └── main.go                  # 服务启动入口：重试连接 OpenGauss/Redis/Nacos、注册实例与优雅退出
├── internal/
│   ├── auth/
│   │   └── jwt.go                   # HS256 JWT 签发与验签（自定义 Struct Claims，sub 为 int64）
│   ├── config/
│   │   └── config.go                # 读取环境变量、规范化 Nacos public 命名空间（转空串 ""）
│   ├── discovery/
│   │   └── discovery.go             # Nacos v2 gRPC 注册与轮询发现（支持 static 静态模式回退）
│   ├── handler/
│   │   ├── auth_handler.go          # /api/v1/auth/register、login、me 处理器（bcrypt 与参数校验）
│   │   └── health_handler.go        # /health 扁平 JSON 健康检查（区分 ok / degraded / down）
│   ├── middleware/
│   │   ├── metrics.go               # Prometheus http_requests_total 与耗时直方图（路由模板防基数爆炸）
│   │   ├── ratelimit.go             # Redis 60 秒计数窗口限流（Redis 异常时自动降级本地内存窗口）
│   │   ├── request_id.go            # X-Request-Id 生成与全链路透传
│   │   └── security.go              # 全路由伪造 Header 清洗、/internal/* 拦截、Method+Path JWT 鉴权
│   ├── proxy/
│   │   └── proxy.go                 # 反向代理 + TwoStepCircuitBreaker 熔断 + SSE FlushInterval:-1 透传
│   ├── repo/
│   │   └── user_repo.go             # OpenGauss users 表访问、启动哨兵账号 bcrypt 初始化、RETURNING id
│   ├── response/
│   │   └── envelope.go              # 统一 JSON 信封结构与 40001~50302 标准业务错误码常量
│   └── router/
│       ├── router.go                # Gin 引擎装配与中间件挂载顺序定义
│       └── router_test.go           # 自动化单元测试（鉴权、Header 清洗、限流、熔断、SSE、健康检查）
├── Dockerfile                       # golang:1.22-alpine -> alpine:3.19 多阶段构建（非 root 运行）
├── go.mod / go.sum                  # Go 模块依赖声明
├── DEFENSE_QA.md                    # 现场答辩技术要点与问答准备
└── SOURCE_STRUCTURE.md              # 本源码结构说明文档
```

## 核心包职责说明

- **`cmd/server`**：协调启动顺序——先带重试连接 OpenGauss 并自动替换 `__SEED_ON_BOOT__` 哨兵密码，再连接 Redis（可降级）与 Nacos 注册实例，收到 `SIGINT`/`SIGTERM` 后先从 Nacos 注销再优雅停机。
- **`internal/middleware`**：严格按照 `RequestID -> Metrics -> HeaderSanitizer -> BlockInternal -> JWTAuth -> RateLimit` 顺序执行，防止任何外部伪造 `X-User-Id` 或 `X-Internal-Token` 透传到下游微服务。
- **`internal/proxy`**：为 `problem-submission` 和 `ai-agent` 分别维护独立熔断器与连接池；`ai-agent` 代理启用 `FlushInterval: -1` 与 `ResponseHeaderTimeout: 60s`，确保 SSE 流实时吐出且不被总请求超时截断。
