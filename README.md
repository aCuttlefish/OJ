# OJ Microservices + AI Debug Agent (`oj-microservices`)

基于 Go + Python 异构微服务架构与受限容器沙箱的在线代码评测（Online Judge）及 AI Debug Agent 系统。

## 第二组课程材料

[课程汇报 PPT](docs/第二组-微服务在线评测系统与AI调试助手-课程汇报.pptx)　·　[15 分钟实机演示](docs/第二组-微服务在线评测系统与AI调试助手-实机演示.mp4)

[八份课程文档与录像章节](docs/README.md)　·　[部署截图与核验记录](docs/部署实拍/README.md)　·　[架构评估与测试结果](docs/04-软件体系结构评估报告.md)

## 核心特性

- **异构微服务与服务治理**：网关与核心业务使用 Go（Gin），判题沙箱与 AI 编排使用 Python（FastAPI），通过 Nacos 实现服务注册发现（支持 `static` 直连回退）。
- **网关限流与熔断**：`gateway-auth` 集成 JWT HS256 无状态鉴权、外部 `/internal/*` 拦截、请求头清洗、Redis Lua ZSET 滑动窗口限流（含本地内存降级）、`gobreaker.TwoStepCircuitBreaker` 熔断器（按响应头判定恢复）及 `MaxIdleConnsPerHost: 100` 连接池，并为 SSE 诊断流配置无缓冲实时代理。
- **高并发题库与异步提交**：内置 106 道算法题（含 Hot 100），支持服务端分页、难度筛选与关键词检索；Redis 缓存支持随机 TTL 抖动、`__NOT_FOUND__` 空值占位防穿透与 Singleflight 防击穿；提交支持 `Idempotency-Key` 幂等锁、RabbitMQ 异步解耦及 5 分钟超时任务补偿扫描。
- **弹性受限判题沙箱**：`judge-worker` 支持 Python 3 与 C++17，支持判定 `AC` / `WA` / `TLE` / `MLE` / `RE` / `CE` / `SE`；采用编译期与运行期分别配置的 `prlimit` 资源限制、最小环境变量白名单、`os.wait4` 内存采样与 `os.killpg` 超时强制终止（SIGKILL）；基于 RabbitMQ `prefetch=1` + Manual Ack 实现无状态横向扩容（`--scale judge-worker=N`）。
- **AI Debug Agent 自动诊断**：独立 `ai-agent` 微服务支持 `fix`（完整修复）与 `hint`（启发提示）模式及多轮追问（`history`）；服务先读取提交详情并检查归属，模型工具复用这份上下文，按需调用判题沙箱验证样例。支持 SSE 流式输出、Redis 缓存、进程内同键请求合并和多模型配置。诊断服务不可达时网关返回 `50301`，外部模型请求失败时服务提供规则分析和 `50302`。
- **可观测性**：所有微服务统一暴露 `/health` 与 `/metrics`（路由模板化标签防基数爆炸），Prometheus 采集服务指标。配置 Grafana 数据源和看板后，可以观察请求延迟、判题结果分布与 AI Token 用量（`ai_llm_tokens_total`）。

## 服务与组件一览

| 组件 | 技术栈 | 容器端口 | 职责说明 | 文档 |
| :--- | :--- | :--- | :--- | :--- |
| `gateway-auth` | Go 1.22 / Gin | `8080` | 统一 API 网关、JWT 鉴权、限流、熔断器、SSE 反向代理 | [README](services/gateway-auth/README.md) |
| `problem-submission` | Go 1.22 / Gin | `8081` | 题库管理、分页/搜索、Redis 缓存、幂等提交、RabbitMQ 投递 | [README](services/problem-submission/README.md) |
| `ai-agent` | Python 3.11 / FastAPI | `8082` | Function Calling Debug Agent、SSE 流式输出、缓存与降级 | [README](services/ai-agent/README.md) |
| `judge-worker` | Python 3.11 / FastAPI | `8083`（仅内网） | 无状态弹性判题沙箱与 `dry-run` 试运行接口 | [README](services/judge-worker/README.md) |
| `frontend` | Vue 3 / Vite / Nginx | `80` | 题库浏览、提交与轮询、AI Debug 诊断侧边栏、管理端建题/导入 | [README](frontend/README.md) |
| 基础设施 | OpenGauss 5.0 / Redis 7 / RabbitMQ 3.13 / Nacos 2.3.2 / Prometheus / Grafana | `5432` / `6379` / `5672,15672` / `8848,9848` / `9090` / `3000`（主机默认映射 3001） | 存储、缓存与限流、异步队列、注册中心与监控告警 | [容器化部署记录](docs/05-Docker容器化部署.md) |

## 目录结构

```text
oj-microservices/
├── services/
│   ├── gateway-auth/          # Go API 网关与认证服务
│   ├── problem-submission/    # Go 题库与提交服务
│   ├── ai-agent/              # Python AI Debug Agent 服务
│   └── judge-worker/          # Python 弹性判题沙箱服务
├── frontend/                  # Vue 3 + Vite + Nginx 前端工程
├── deploy/
│   ├── docker-compose.infra.yml       # OpenGauss / Redis / RabbitMQ / Nacos
│   ├── docker-compose.app.yml         # 4 个微服务 + 前端 + Prometheus / Grafana
│   ├── docker-compose.judge-node.yml  # 独立判题计算节点编排（含 judge-lb）
│   ├── nginx/judge-lb.conf            # 判题节点内网负载均衡配置
│   ├── prometheus/                    # 单机与双节点 Prometheus 采集配置
│   ├── locust/locustfile.py           # 并发压测脚本
│   └── sql/                           # OpenGauss PG 兼容初始化与授权脚本
├── docs/                      # 需求、架构、契约、评估、部署与详细设计文档
└── .env.example               # 环境变量模板
```

## 快速开始

### 1. 配置环境变量

```bash
cp .env.example .env
```

按需修改 `.env` 中的数据库/队列口令与 `INTERNAL_API_TOKEN`。如需接入真实大模型（DeepSeek 等 OpenAI 兼容接口），填写 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 并设 `LLM_MOCK_MODE=false`；离线调试或压测时设 `LLM_MOCK_MODE=true`。

### 2. 启动基础设施与应用

```bash
# 第一步：启动 OpenGauss、Redis、RabbitMQ、Nacos（等待约 30~40s 至全部 healthy）
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml --env-file .env ps

# 第二步：构建并启动 4 个微服务、前端与监控组件
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

### 3. 默认访问地址

- 前端入口：`http://localhost:3000`（可通过 `FRONTEND_PORT` 调整，云端部署设为 `80`）
- 网关健康检查：`http://localhost:8080/health`
- Nacos 控制台：`http://localhost:8848/nacos`
- RabbitMQ 控制台：`http://localhost:15672`
- Prometheus / Grafana：`http://localhost:9090` / `http://localhost:3001`

### 4. 判题节点横向扩容

`judge-worker` 不绑定宿主机端口，可直接扩缩容：

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3
```

## 自动化测试

从仓库根目录执行。Go 需安装对应工具链，Python 建议使用独立虚拟环境并安装各自的开发依赖，沙箱用例还需要 Linux、`prlimit` 和 `g++`。各条命令在子目录中运行，结束后自动回到仓库根目录。

```bash
(cd services/gateway-auth && go test -count=1 -v ./...)
(cd services/problem-submission && go test -count=1 -v ./...)
(cd services/ai-agent && python -m pip install -r requirements-dev.txt && python -m pytest -q)
(cd services/judge-worker && python -m pip install -r requirements-dev.txt && python -m pytest -q)
(cd frontend && npm ci && npm run build)
```

记录测试结果时附上 `git rev-parse --short HEAD`、环境与命令。Python 的参数化用例会展开，Go 子测试会单独输出，报告应分服务列出实际通过、跳过和失败情况。前端构建单独记录。

## 本地实验复核

[12 月 28 日实验记录](docs/evidence/local-20261228/README.md)收录了源码核对、题库镜像发布与回读、业务联调及故障注入结果。三轮各 50 次并发提交全部受理，只有第二轮受理 P99 低于 100 ms。[AI 服务换版实验](docs/evidence/local-20261228/s9/README.md)核对了原版、演练版及恢复原版时的诊断输出和服务进程。验证范围为本地进程，华为云部署材料见文档 08。

## 文档导航

从[课程汇报 PPT](docs/第二组-微服务在线评测系统与AI调试助手-课程汇报.pptx)了解整体方案。验证设计时可对照需求、架构和评估报告中的 S1–S9。本地启动命令见上方“快速开始”。文档 05 记录镜像构建与发布，文档 07 展示 IDE 中的源码结构，文档 08 记录华为云双节点部署和判题扩容。

- [01 需求分析](docs/01-需求分析.md)
- [02 软件体系结构设计](docs/02-软件体系结构设计.md)
- [03 接口与消息契约](docs/03-接口与消息契约.md)
- [04 体系结构分析与评估](docs/04-软件体系结构评估报告.md)
- [05 Docker 容器化部署](docs/05-Docker容器化部署.md)
- [06 软件详细设计](docs/06-软件详细设计.md)
- [07 源码结构与 IDE 截图](docs/07-源码结构.md)
- [08 华为云双节点部署](docs/08-华为云双节点部署.md)
