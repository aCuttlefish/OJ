# Problem & Submission Service (`services/problem-submission`)

题库管理与代码提交服务，基于 **Go 1.22 + Gin** 构建，容器内固定监听 `SERVICE_PORT=8081`。

## 核心功能

- **题库管理与检索**：预置 106 道算法题（含 Hot 100），支持服务端分页、难度筛选与关键词搜索（自动转义 `LIKE` 通配符）；公开详情仅返回样例。管理员可通过编辑接口查看完整测试用例，判题服务通过内部接口读取测试点。
- **Redis 缓存防护**：题目列表采用版本号逻辑失效（`INCR oj:problems:list:ver`），题目详情支持随机 TTL 抖动、`__NOT_FOUND__` 空值占位防穿透与 Singleflight 防击穿；可通过 `CACHE_ENABLED=false` 旁路读缓存用于对比测试。
- **幂等提交与异步解耦**：通过 `Idempotency-Key` 在 Redis 加 30 秒防重锁（同一用户复用该键时返回 `40901`）；提交记录先以 `PENDING` 落库 OpenGauss，经 RabbitMQ Publisher Confirms 确认入队后返回 HTTP `202`。
- **状态管理与超时补偿**：接收 `judge-worker` 的 `JUDGING` 部分更新与终态回写（落库后失效旧缓存）；后台协程每分钟扫描超过 5 分钟仍滞留于 `PENDING`/`JUDGING` 的记录并补偿置为 `SE`。
- **可观测性**：暴露 `/health`（区分 OpenGauss/RabbitMQ 核心依赖与 Redis 可降级依赖）和 `/metrics`（Prometheus 文本格式指标）。

## 目录结构

```text
services/problem-submission/
├── cmd/server/
│   └── main.go                  # 启动 HTTP 服务、连接依赖与优雅停机
├── internal/
│   ├── api/
│   │   ├── api.go               # 路由注册、身份校验、统一响应信封与 Request ID
│   │   ├── problems.go          # 题目列表/详情、管理员建题/编辑、内部取用例
│   │   ├── submissions.go       # 提交代码、历史/详情查询、判题结果回写
│   │   ├── monitor.go           # /health 与 /metrics
│   │   └── api_test.go          # httptest 接口、鉴权与监控测试
│   ├── config/
│   │   ├── config.go            # 环境变量读取、校验与 DSN 构造
│   │   └── config_test.go
│   ├── discovery/
│   │   ├── discovery.go         # Nacos 注册、重试与退出注销
│   │   └── discovery_test.go
│   ├── model/model.go           # 公共/内部数据结构、MQ 消息体与终态判断
│   ├── service/
│   │   ├── service.go           # 缓存策略、幂等控制、写库与 MQ 投递编排
│   │   ├── singleflight.go      # 热点缓存回源并发合并
│   │   └── service_test.go
│   ├── repo/
│   │   ├── problem.go           # 题目 CRUD 与公开/隐藏用例分离查询
│   │   ├── submission.go        # 提交写入、分页查询、联表详情与条件更新
│   │   └── repo_test.go
│   └── mq/
│       ├── publisher.go         # 队列声明、消息发布、Confirm 确认与断线重连
│       └── publisher_test.go
├── Dockerfile                   # golang:1.22-alpine -> alpine:3.19 多阶段构建（非 root 运行）
├── .dockerignore
├── go.mod / go.sum
└── README.md
```

## 接口交互概览

| 调用方 | 接口 | 说明 |
| :--- | :--- | :--- |
| `gateway-auth` | `GET /api/v1/problems`、`GET /api/v1/problems/:id`、`POST /api/v1/problems`、`PUT /api/v1/problems/:id` | 读接口公开，新增/编辑需管理员身份 |
| `gateway-auth` | `POST /api/v1/submissions`、`GET /api/v1/submissions`、`GET /api/v1/submissions/:id` | 提交成功返回 `202`；同用户 30s 重复幂等键返回 `40901`；单条查询限本人或管理员 |
| `gateway-auth` | `GET /api/v1/problems/:id/admin` | 仅管理员可读，含完整 `test_cases` |
| `judge-worker` | `GET /internal/v1/problems/:id/testcases`、`PUT /internal/v1/submissions/:id/status` | 需 `X-Internal-Token`；先写 `JUDGING`，再回写终态 |
| `ai-agent` | `GET /internal/v1/submissions/:id/detail` | 需 `X-Internal-Token`；扁平返回题面、限制、源码与判题结果 |

## 数据库初始化说明

- 使用 `github.com/lib/pq v1.10.9` + `database/sql` 连接 OpenGauss 5.0（受信任容器网络内 `sslmode=disable`，`GS_HOST_AUTH_METHOD=md5`、`password_encryption_type=1`）。
- 首次启动由 [bootstrap_opengauss.sh](../../deploy/sql/bootstrap_opengauss.sh) 创建 `PG` 兼容模式业务库并导入 [init_opengauss.sql](../../deploy/sql/init_opengauss.sql)，随后由 [zz_grant_permissions.sh](../../deploy/sql/zz_grant_permissions.sh) 授予业务账号表与序列权限。
- 预置管理员与测试账号的密码占位符在 `gateway-auth` 首次启动时自动替换为 bcrypt 哈希。

## 本地启动与测试

```bash
# 通过 Docker Compose 启动（需在仓库根目录先准备 .env）
docker compose --env-file .env -f deploy/docker-compose.infra.yml up -d --wait
docker compose --env-file .env -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml up -d --build problem-submission

# 运行单元测试与静态检查（无需启动外部中间件）
cd services/problem-submission
go test -v ./...
go vet ./...

# 构建镜像
docker build -t oj-problem-submission:test .
```

直接独立运行 `go run ./cmd/server` 时，需在进程环境中显式设置 `OPENGAUSS_*`、`REDIS_*`、`RABBITMQ_*`、`INTERNAL_API_TOKEN` 及 `DISCOVERY_MODE=static`（程序不自动加载 `.env`）。对外访问请始终经由 `gateway-auth`，避免直接暴露 `8081` 端口。

## 相关文档

- [接口与消息契约](../../docs/03-api-contract.md)
- [软件详细设计](../../docs/06-detailed-design.md)
