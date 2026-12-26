# AGENTS.md — AI Coding Harness 协作与工程规范

本仓库用于 4 人并行使用 AI Harness 开发微服务在线评测系统（`oj-microservices`）。任何 AI 编码代理在修改代码前，**必须完整阅读本文件及 `docs/03-api-contract.md`**。

---

## 1. 不可违反的冻结契约（Frozen Contracts）

以下文件定义了跨服务通信的唯一事实来源（Single Source of Truth）。**任何单个成员的 AI Harness 均禁止擅自修改以下文件**：

- `docs/03-api-contract.md`（接口路径、JSON 响应信封、错误码、JWT Claims、转发 Header、RabbitMQ 交换机/队列/消息体、Redis Key 前缀、Nacos 服务名）
- `deploy/sql/init_opengauss.sql`（仅彭启诚在群内对齐后可维护）
- `AGENTS.md`、`.env.example`

如发现契约缺漏或字段冲突，停止修改公共文件，向你的操作人报告并在团队群内确认后由组长合入 `main`。

---

## 2. 目录所有权矩阵（严格隔离，避免合并冲突）

| 成员 | 分支 | 允许修改的代码/部署目录 | 对应的任务书 |
| :--- | :--- | :--- | :--- |
| 陈宏伟 | `feat/gateway-chw` | `services/gateway-auth/`、`frontend/`、`docs/01-requirements.md`、`docs/02-architecture.md`、`docs/06-detailed-design.md`（网关/前端章节） | `docs/tasks/task-1-chenhongwei-gateway.md` |
| 彭启诚 | `feat/problem-pqc` | `services/problem-submission/`、`deploy/sql/`、`deploy/docker-compose.infra.yml`、`docs/06-detailed-design.md`（数据库/题库章节） | `docs/tasks/task-2-pengqicheng-problem.md` |
| 武瑷恬 | `feat/agent-wat` | `services/ai-agent/`、`docs/06-detailed-design.md`（AI Agent 章节） | `docs/tasks/task-3-wuaitian-ai-agent.md` |
| 刘罡甫 | `feat/judge-lgf` | `services/judge-worker/`、`deploy/docker-compose.app.yml`、`deploy/docker-compose.judge-node.yml`、`deploy/prometheus/`、`deploy/nginx/`、`deploy/locust/`、`docs/04-evaluation-plan.md`、`docs/05-deployment-guide.md`、`docs/06-detailed-design.md`（判题沙箱章节） | `docs/tasks/task-4-liugangfu-judge-deploy.md` |

**禁止越界修改其他成员负责的 `services/*` 目录。**

---

## 3. 冻结技术参数速查（写代码前必须核对）

1. **Docker 网络名**：`oj-net`
2. **Nacos 注册服务名与监听端口**：
   - Group：`DEFAULT_GROUP`
   - Namespace：`NACOS_NAMESPACE` **默认为空字符串 `""`**（Nacos 2.x 默认 `public` 命名空间的真实 `namespaceId` 为 `""`，若环境变量误填 `"public"`，各服务代码必须将其规范化为 `""`）。
   - 服务名与容器内部固定监听端口（读取环境变量 `SERVICE_PORT`，切勿读取宿主机映射变量 `GATEWAY_PORT`/`PROBLEM_SERVICE_PORT` 等）：
     - `gateway-auth`（`8080`）
     - `problem-submission`（`8081`）
     - `ai-agent`（`8082`）
     - `judge-worker`（`8083`）
   - 若环境变量 `REGISTER_IP` 非空，向 Nacos 注册时优先使用 `REGISTER_IP` 作为实例 IP；否则自动探测本地/容器网络 IP。
   - 所有服务必须支持环境变量 `DISCOVERY_MODE=nacos|static`，当为 `static` 时使用 `PROBLEM_SERVICE_URL` / `AI_AGENT_SERVICE_URL` / `JUDGE_SERVICE_URL` 直连，方便本地脱离 Nacos 单测。
3. **统一 JSON 响应信封**：
   ```json
   { "code": 0, "message": "ok", "data": {}, "request_id": "uuid" }
   ```
4. **判题状态枚举（严格大写）**：`PENDING`, `JUDGING`, `AC`, `WA`, `TLE`, `MLE`, `RE`, `CE`, `SE`
5. **支持语言枚举（严格小写）**：`python`, `cpp`
6. **RabbitMQ**：Exchange=`oj.judge.exchange`（`direct`, `durable=true`, `auto_delete=false`），Queue=`oj.judge.queue`（`durable=true`, `auto_delete=false`, `exclusive=false`），RoutingKey=`judge.task`
7. **内部接口鉴权**：所有 `/internal/v1/*` 接口必须校验请求头 `X-Internal-Token == INTERNAL_API_TOKEN`；网关必须拦截外部对 `/internal/*` 的访问并返回 `40301`。
8. **可观测性端点**：4 个服务都必须实现 `GET /health`（返回服务名和依赖状态）和 `GET /metrics`（Prometheus text 格式）。

---

## 4. 每个微服务必须交付的清单（缺一不可）

在向你的操作人汇报“开发完成”前，每个服务目录 `services/<service-name>/` 下必须具备：

1. **完整可编译/可运行的源代码**（Go 1.22+ 或 Python 3.11+）。
2. **生产级 `Dockerfile`**：
   - Go 服务采用多阶段构建（`golang:1.22-alpine` -> `alpine:3.19`，由于 `nacos-sdk-go/v2` 需写入 `/tmp/nacos/*` 缓存与日志，切勿使用无文件系统目录的 `scratch`），镜像体积尽量控制在 30MB 左右；
   - Python 服务采用 `python:3.11-slim`，显式创建非 root 用户（尤其是 `judge-worker`），清理缓存减少层体积；
   - 必须保证在无外网代理或配置国内镜像源时可稳定构建（预留 `GOPROXY` / `PIP_INDEX_URL` build-arg）。
3. **自动化测试**：
   - Go 服务：`go test ./...` 通过（核心路由、鉴权、幂等、状态机等）；
   - Python 服务：`pytest` 通过（包含 LLM Mock 模式下的 Agent 闭环测试，或沙箱 AC/WA/TLE/RE/CE 用例测试）。
4. **`SOURCE_STRUCTURE.md`**：
   - 课程 PPT 第 9~12 页硬性要求“源码结构文档（目录树截图 + 各包/目录文字说明）”。请按标准树形结构列出所有核心文件及其职责，方便组员直接截图写进文档。
5. **`DEFENSE_QA.md`**：
   - 课程要求现场每位组员单独回答老师提问。请用通俗直白的中文总结：本模块的核心执行流程、关键设计取舍、常见报错排查点，以及 5~8 个老师最可能问的架构问题与标准答法。

---

## 5. 代码、环境变量与健壮性规范

- **严禁硬编码密钥与地址，环境变量名严格对齐 `.env.example`**：
  - OpenGauss：`OPENGAUSS_HOST`、`OPENGAUSS_PORT`、`OPENGAUSS_DB`、`OPENGAUSS_USER`、`OPENGAUSS_PASSWORD`
  - Redis：`REDIS_HOST`、`REDIS_PORT`、`REDIS_PASSWORD`、`REDIS_DB`
  - RabbitMQ：`RABBITMQ_HOST`、`RABBITMQ_PORT`、`RABBITMQ_USER`、`RABBITMQ_PASSWORD`、`RABBITMQ_VHOST`
  - 安全与模型：`JWT_SECRET`、`JWT_EXPIRE_HOURS`、`INTERNAL_API_TOKEN`、`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`、`LLM_TIMEOUT_SECONDS`、`LLM_MOCK_MODE`
- **启动依赖重试（避免 Compose 并行启动时直接退出或漏注册）**：
  - 当一键拉起 `infra + app` 时，OpenGauss 和 Nacos 往往需要 20~40s 初始化。所有服务启动连接 OpenGauss、Redis、RabbitMQ 及注册 Nacos 时必须内置**指数退避或间隔重试机制**（绝不允许因第一次连不上 Nacos 就只打一行日志并永久不注册，或直接 panic）。
- **内存约束**：所有容器最终会跑在个人 VMware 虚拟机和 4C8G 华为云上，Go 编译产物保持轻量化，Python 避免引入体积庞大的无用科学计算包（如 torch/transformers）。
- **优雅退出与超时控制**：所有对外 HTTP 调用必须显式设置 timeout（下游同步接口一般 5s，AI Agent 接口设首字节超时 `ResponseHeaderTimeout: 60s` 且不设总请求超时以免截断流式输出）；服务退出时向 Nacos 注销实例（当 `NACOS_DEREGISTER_ON_EXIT=false` 时跳过注销，防止 ECS-2 共享 IP 多副本单节点退出误摘除整组服务）。
- **保留他人注释与文档**：不要随意删除已有注释和跨模块约定。
