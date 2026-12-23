# Problem & Submission Service (`services/problem-submission`)

- **负责人**：彭启诚（分支 `feat/problem-pqc`）
- **技术栈**：Go 1.22 + Gin + OpenGauss + Redis + RabbitMQ + Nacos（端口 `8081`）
- **必读规范**：
  1. [../../AGENTS.md](../../AGENTS.md)
  2. [../../docs/03-api-contract.md](../../docs/03-api-contract.md)
  3. [../../docs/tasks/task-2-pengqicheng-problem.md](../../docs/tasks/task-2-pengqicheng-problem.md)

题库服务向网关提供题面、提交和查询接口。判题机通过 RabbitMQ 接收任务，再调用内部接口取用例、回写结果。AI Agent 通过提交编号读取题面、源码和判题结果。可对照[源码结构](SOURCE_STRUCTURE.md)、[详细设计](../../docs/06-detailed-design.md)和[答辩问答](DEFENSE_QA.md)阅读。

## 本地启动

在仓库根目录准备 `.env`，可从 [.env.example](../../.env.example) 复制并设置数据库、消息队列密码和内部令牌。保留已有配置，避免提交真实凭据。以下命令使用 Compose 的内部主机名和默认端口。

```sh
docker compose --env-file .env -f deploy/docker-compose.infra.yml up -d --wait
docker compose --env-file .env -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml up -d --build problem-submission
curl -fsS http://localhost:8081/health
curl -fsS http://localhost:8081/api/v1/problems/1
```

直接访问 8081 仅用于受信任环境中的开发测试。对外访问应经过网关，限制外部对 8081 的访问，避免客户端伪造身份头。单独启动本服务时没有判题消费者，提交会保持 `PENDING`，直到判题机接走任务并回写。

**独立调试**时，在当前进程中设置环境变量，将 `OPENGAUSS_HOST`、`REDIS_HOST`、`RABBITMQ_HOST` 指向本机并使用实际映射端口。设置 `DISCOVERY_MODE=static` 即可脱离 Nacos，在本目录执行 `go run ./cmd/server`。程序读取进程环境，不自动加载 `.env`。缺少 `OPENGAUSS_PASSWORD`、`RABBITMQ_PASSWORD` 或 `INTERNAL_API_TOKEN` 时会报告对应配置名并退出。

## 与其他模块联调

| 使用方 | 调用方式 | 核对要点 |
| --- | --- | --- |
| 网关 | `GET /api/v1/problems`、`GET /api/v1/problems/:id`、`POST /api/v1/problems` | 读操作公开，新增要有管理员身份。题目详情只有公开样例 |
| 网关 | `POST /api/v1/submissions`、`GET /api/v1/submissions`、`GET /api/v1/submissions/:id` | 投递成功返回 202。同一用户在 30 秒内重复使用同一个幂等键返回 40901。本人或管理员可看单条提交 |
| 判题机 | `GET /internal/v1/problems/:id/testcases` 和 `PUT /internal/v1/submissions/:id/status` | 消费 `oj.judge.queue`，先回写 JUDGING，再回写终态。完成回写后确认消费 |
| AI Agent | `GET /internal/v1/submissions/:id/detail` | 扁平返回题目和源码等信息。无失败用例时 `failed_case` 为 null |

内部接口要求 `X-Internal-Token`。缓存开关 `CACHE_ENABLED=false` 只旁路读缓存，仍使用 Redis 幂等锁。Redis 断开时读题回源，带幂等键的提交因无法确认唯一性而返回 50001。RabbitMQ 断开时，投递失败的待判记录会标为 SE。可在 `/health` 检查依赖状态，在 `/metrics` 查看请求数和耗时。

## 数据库交接

- 本服务与网关共用 `github.com/lib/pq v1.10.9` 和 `database/sql`，驱动名为 `postgres`。在本项目的受信任容器网络中使用 `sslmode=disable`。镜像配置 `GS_HOST_AUTH_METHOD=md5`、`password_encryption_type=1`。
- `opengauss/opengauss:5.0.0` 的系统用户为 `opengauss`。镜像拒绝 `accept_empty_str`，首次启动由 [bootstrap_opengauss.sh](../../deploy/sql/bootstrap_opengauss.sh) 创建 PG 兼容业务库，仅跳过冻结 SQL 中不兼容的 SET 行，原样执行表结构和种子数据，再由 [授权脚本](../../deploy/sql/zz_grant_permissions.sh) 授权。应用连接 `OPENGAUSS_DB` 指定的业务库。
- 首次导入应有 2 个账号和 5 道题。首次启动网关后，两个密码占位符会替换为 bcrypt 哈希。旧数据卷不会重新执行初始化脚本。遇到历史初始化失败或 A 模式旧库，先备份并另建空卷验证，保留原卷以便迁移。

## 自动化验证

在服务目录中使用 Go 1.22 运行以下命令。单测使用替身和内存 Redis，无需启动基础设施。

```sh
go test ./...
go vet ./...
docker build -t oj-problem-submission:test .
```

构建使用 BuildKit，支持通过 `--build-arg GOPROXY=...` 设置 Go 模块代理。最终镜像使用 Alpine 3.19 和非 root 用户 `oj`。
