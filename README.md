# OJ Microservices + AI Debug Agent (`oj-microservices`)

北京理工大学《软件体系结构原理与方法》课程小组大作业仓库：基于异构微服务架构（Go + Python）与容器沙箱的在线代码评测（OJ）及 AI Debug Agent 系统。

## 1. 核心架构与技术栈

- **服务拆分（4 个独立微服务 + 极简前端）**：
  1. `gateway-auth`（Go / Gin，容器端口 `8080`）：API 网关、JWT 鉴权、Nacos 服务发现、Redis 60 秒计数窗口限流、下游熔断降级（gobreaker）、SSE 流式代理。
  2. `problem-submission`（Go / Gin，容器端口 `8081`）：题库管理、代码提交与防重幂等、OpenGauss 持久化、Redis 热点缓存、RabbitMQ 异步任务投递。
  3. `ai-agent`（Python 3.11 / FastAPI，容器端口 `8082`）：AI Debug Agent 编排，通过 Function Calling 联动题库服务与判题沙箱服务，SSE 流式输出、Redis 缓存与超时降级。
  4. `judge-worker`（Python 3.11 / FastAPI + RabbitMQ Consumer，内部端口 `8083`，不绑定宿主机端口）：无状态弹性判题沙箱，支持 `python` / `cpp`，受限资源子进程隔离与超时强杀，支持 `--scale judge-worker=N` 横向扩容。
  5. `frontend`（Vue 3 + Vite + Nginx，容器端口 `80`；本地默认映射到宿主机 `3000`，华为云设为 `80`）：极简 3 页面（题目列表、提交与状态页、AI Debug 侧边栏）。
- **基础设施组件**：OpenGauss 5.0.0（`5432`）、Redis 7（`6379`）、RabbitMQ 3.13（`5672`/`15672`）、Nacos 2.3.2（`8848`/`9848`）、Prometheus（`9090`）、Grafana（`3001`）。

## 2. 四人分工看板

| 成员 | Git 分支 | 负责代码目录 | 全局技术与核心交付物 | 个人兜底里程碑 |
| :--- | :--- | :--- | :--- | :--- |
| **陈宏伟**（组长） | `feat/gateway-chw` | `services/gateway-auth/`、`frontend/` | Nacos 服务发现、JWT、限流与熔断降级、需求与架构文档 | PR 合入把关 + 20 分钟答辩 PPT |
| **彭启诚** | `feat/problem-pqc` | `services/problem-submission/`、`deploy/sql/`、`deploy/docker-compose.infra.yml` | OpenGauss 容器化与建模、Redis 缓存一致性、MQ 投递与幂等 | **VMware 虚拟机组装（密码 `123456`）** |
| **武瑷恬** | `feat/agent-wat` | `services/ai-agent/` | Function Calling 闭环工具调用、SSE 流式响应、LLM 超时降级 | **15 分钟演示录屏策划与成片** |
| **刘罡甫** | `feat/judge-lgf` | `services/judge-worker/`、`deploy/docker-compose.app.yml`、`deploy/docker-compose.judge-node.yml`、`deploy/locust/`、`deploy/nginx/` | 判题隔离沙箱、多副本横向扩容、华为云双机+SWR部署、压测评估 | **华为云运维 + 体系结构评估报告** |

## 3. 快速启动（基础设施底座）

```bash
# 1. 复制环境变量模板并按需修改（勿提交 .env）
cp .env.example .env

# 2. 启动 OpenGauss、Redis、RabbitMQ、Nacos
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d

# 3. 确认健康状态（等待约 30~40s，全部为 healthy）
docker compose -f deploy/docker-compose.infra.yml ps
```

当所有 4 个微服务开发并打包完成后，启动全栈应用与监控：

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

## 4. 组员使用 AI Harness 并行开发指南

1. **拉取仓库并切到自己的个人分支**：
   - 陈宏伟：`git checkout -b feat/gateway-chw`
   - 彭启诚：`git checkout -b feat/problem-pqc`
   - 武瑷恬：`git checkout -b feat/agent-wat`
   - 刘罡甫：`git checkout -b feat/judge-lgf`
2. **向你的 AI Coding Harness（Claude Code / Cursor / Codex / Antigravity 等）发送的起始指令**：
   > 请先阅读根目录的 `AGENTS.md`、`docs/03-api-contract.md` 和 `docs/tasks/<你的任务书文件名>.md`。严格遵守目录边界和冻结契约，开始实现我负责的模块，并生成对应的 `Dockerfile`、自动化测试、`SOURCE_STRUCTURE.md` 和 `DEFENSE_QA.md`。
3. **开发过程中遇到契约变更怎么办**：严禁单方面修改 `docs/03-api-contract.md` 或 `deploy/sql/init_opengauss.sql`。若确需调整字段，在团队群同步确认后提 PR 合并到 `main`，再让全员 `rebase`。

## 5. 文档索引与课程第 9 页交付物对照

- [AI Agent 协作规范](AGENTS.md)
- [01 需求分析文档](docs/01-requirements.md)
- [02 软件体系结构设计](docs/02-architecture.md)
- [03 冻结接口与消息契约](docs/03-api-contract.md)
- [04 软件体系结构分析与评估方案](docs/04-evaluation-plan.md)
- [05 部署与交付指南（本地 / 华为云 / VMware / 录屏）](docs/05-deployment-guide.md)
- [06 软件详细设计说明书（数据库 / 模块分层 / 状态机 / 前端设计）](docs/06-detailed-design.md)
- 个人任务书：[陈宏伟](docs/tasks/task-1-chenhongwei-gateway.md) | [彭启诚](docs/tasks/task-2-pengqicheng-problem.md) | [武瑷恬](docs/tasks/task-3-wuaitian-ai-agent.md) | [刘罡甫](docs/tasks/task-4-liugangfu-judge-deploy.md)

| 课程第 9 页要求提交文档 | 对应仓库素材位置 | 主责成员 |
| :--- | :--- | :--- |
| 1. 需求文档 | `docs/01-requirements.md` | 陈宏伟 |
| 2. 设计文档（架构设计 + 功能/详细设计） | `docs/02-architecture.md`、`docs/03-api-contract.md`、`docs/06-detailed-design.md` | 陈宏伟、彭启诚、武瑷恬 |
| 3. 体系结构分析与评估报告（第 7 页第 3 项） | `docs/04-evaluation-plan.md` | 刘罡甫、武瑷恬 |
| 4. 源码结构文档（截图 + 文字说明） | 汇总 `frontend/SOURCE_STRUCTURE.md` 与 4 个 `services/*/SOURCE_STRUCTURE.md` | 全员各自提供 |
| 5. Docker 部署文档 & 云端部署文档（截图 + 文字说明） | `docs/05-deployment-guide.md`（实际构建、SWR 推送与云端截图） | 刘罡甫、彭启诚 |

## 6. GitHub 首次推送指引（仅建库后执行一次）

```bash
git remote add origin <你的GitHub仓库URL>
git branch -M main
git push -u origin main
```
