# 05 Docker 容器化部署文档

本文档说明 `oj-microservices` 的本地 Docker 部署所需环境、包含的组件、分步启动流程、成功后的验证方式与常见排错。华为云双节点部署见 [08 云端部署文档](08-cloud-deployment.md)。

---

## 1. 环境要求

| 项目 | 最低版本 / 规格 | 实测版本 | 说明 |
| :--- | :--- | :--- | :--- |
| 操作系统 | Ubuntu 22.04 LTS / Windows 10+（WSL 2）/ macOS 13+ | Ubuntu 22.04 LTS | Windows 建议启用 Docker Desktop WSL 2 后端 |
| CPU / 内存 / 磁盘 | 4 vCPU / 8 GiB RAM / 20 GiB 可用磁盘 | 4 vCPU / 8 GiB | OpenGauss 默认上限已限制为 3 GiB |
| Docker Engine | `>= 24.0` | `29.8.2` | 需支持多阶段构建与 `mem_limit` / `pids_limit` |
| Docker Compose | `>= v2.20`（`docker compose` 插件） | `v5.5.1` | 需支持 `--scale` 与 `--env-file` |
| Git | `>= 2.30` | `2.34+` | 用于拉取项目源码 |

---

## 2. 有什么（组件与镜像清单）

本地编排包含 **5 个自研应用镜像** 与 **6 个开源基础设施 / 监控镜像**，均运行在隔离网络 `oj-net` 内。

### 2.1 自研服务镜像

| 服务 | 基础镜像 | 运行用户 | 容器端口 | 实测体积 | 安全与资源配置 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `problem-submission` | `golang:1.22-alpine` -> `alpine:3.19` | `oj` | `8081` | `39.5 MB` | 多阶段构建，仅含静态二进制与 CA 证书 |
| `gateway-auth` | `golang:1.22-alpine` -> `alpine:3.19` | 非 root | `8080` | `45.2 MB` | 多阶段构建，内置连接池上限与熔断器 |
| `frontend` | `node:20-alpine` -> `nginx:1.25-alpine` | Nginx | `80` | `76.0 MB` | 无外部 CDN 依赖，动态 DNS 与无缓冲 SSE |
| `ai-agent` | `python:3.11-slim` | 非 root | `8082` | `237 MB` | 不直连数据库/MQ，通过内部令牌与 Nacos 配置运行 |
| `judge-worker` | `python:3.11-slim` + `g++` + `prlimit` | `ojjudge` | `8083`（仅 `expose`） | `577 MB` | `mem_limit: 512m`、`pids_limit: 128`、`no-new-privileges` |

### 2.2 基础设施与监控镜像

| 组件 | 镜像 / 版本 | 默认端口 | 用途 |
| :--- | :--- | :--- | :--- |
| OpenGauss | `opengauss/opengauss:5.0.0` | `5432` | 存储用户、106 道题目与提交记录 |
| Redis | `redis:7-alpine` | `6379` | 热点缓存、防重幂等锁、滑动窗口限流与 AI 缓存 |
| RabbitMQ | `rabbitmq:3.13-management-alpine` | `5672` / `15672` | 异步判题队列 `oj.judge.queue` 与管理控制台 |
| Nacos | `nacos/nacos-server:v2.3.2` | `8848` / `9848` | 服务注册发现与 `ai-agent-llm.json` 动态配置 |
| Prometheus | `prom/prometheus` | `9090` | 定时采集 4 个后端服务的 `/metrics` 指标 |
| Grafana | `grafana/grafana` | `3001` | 监控面板可视化 |

![Docker 镜像列表与自研服务体积对比](images/docker-deploy/01_docker_images_build.png)

---

## 3. 怎么一步步本地部署

### 第 1 步：克隆仓库并准备环境变量

```bash
git clone https://github.com/aCuttlefish/OJ.git
cd OJ
cp .env.example .env
```

打开 `.env` 按需修改数据库密码、`JWT_SECRET`、`INTERNAL_API_TOKEN`。  
如果没有大模型 API Key（或需要在离线环境下演示），确认设置：

```env
LLM_MOCK_MODE=true
```

如需接入真实大模型，设为 `LLM_MOCK_MODE=false`，并填写 `DEEPSEEK_API_KEY` 或 `Qwen_API_KEY`。

### 第 2 步：启动基础设施并等待健康

```bash
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
```

等待约 `30~40` 秒，执行以下命令确认 OpenGauss、Redis、RabbitMQ、Nacos 全部变为 `healthy`：

```bash
docker compose -f deploy/docker-compose.infra.yml --env-file .env ps
```

### 第 3 步：构建并启动应用服务与监控

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

首次构建会拉取 Go/Python/Node 依赖并编译前端静态资源，约需 2~5 分钟（取决于网络速度）。

### 第 4 步（可选）：横向扩容判题节点

`judge-worker` 不绑定宿主机端口（仅 `expose: ["8083"]`），可以随时按副本数扩容：

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3
```

---

## 4. 部署成功后是什么样子

### 4.1 后端健康检查

执行以下命令，4 个核心服务均应返回 `"status": "ok"`（且依赖项均为 `"ok"`）：

```bash
curl -s http://localhost:8080/health
```

全部容器运行与健康检查正常的状态如下：

![容器运行状态与健康检查快照](images/docker-deploy/02_docker_containers_health.png)

### 4.2 访问地址与测试账号

| 服务 | 访问地址 | 用途 / 预期结果 |
| :--- | :--- | :--- |
| 前端页面 | `http://localhost:3000` | 看到 106 道算法题列表（由 `FRONTEND_PORT` 控制） |
| 网关健康检查 | `http://localhost:8080/health` | 返回 `{"status":"ok","service":"gateway-auth",...}` |
| Nacos 控制台 | `http://localhost:8848/nacos` | 服务列表中可见 4 个服务健康实例 |
| RabbitMQ 管理台 | `http://localhost:15672` | `oj.judge.queue` 显示与 `judge-worker` 副本数一致的消费者 |
| Prometheus | `http://localhost:9090` | Targets 中全部采集任务均为 `UP` |
| Grafana | `http://localhost:3001` | 可查看 Prometheus 数据源与服务监控图表 |

预置测试账号（登录页支持一键填充）：

| 角色 | 用户名 | 密码 | 权限范围 |
| :--- | :--- | :--- | :--- |
| 普通用户 | `student1` | `Student@2026` | 浏览题库、提交代码、查看个人提交、使用 AI 诊断 |
| 管理员 | `admin` | `Admin@2026` | 具备普通用户全部权限，并可新增/编辑题目与隐藏测试点 |

扩容至 3 副本后，`oj.judge.queue` 消费者数自动变为 `3`：

![扩容至 3 副本后的 RabbitMQ 消费者状态](images/cloud-20261228/rabbitmq_scale3.png)

### 4.3 停止与清理

```bash
# 仅停止并移除容器（保留数据库与 Redis 数据卷）
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env down

# 如需彻底清空数据卷重新初始化（谨慎执行）
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env down -v
```

---

## 5. 常见问题与解决办法

**Q1：Docker 拉取基础镜像超时或报错 `TLS handshake timeout` 怎么办？**  
在 Docker 配置（Linux 为 `/etc/docker/daemon.json`，Docker Desktop 为 Settings → Docker Engine）中加入可用镜像加速源（如 `https://docker.1ms.run`、`https://docker.m.daocloud.io`），保存并重启 Docker 后重试。

**Q2：重建 `gateway-auth` 后前端访问接口报 `502 Bad Gateway` 怎么办？**  
项目已在 `frontend/nginx.conf` 配置 `resolver 127.0.0.11 valid=5s ipv6=off;` 并通过变量 `proxy_pass $gateway_upstream` 动态解析容器 IP。若仍出现 502，等待约 5 秒或执行 `docker compose -f deploy/docker-compose.app.yml restart frontend`。

**Q3：OpenGauss 启动失败、报空字符串写入错误或在 8 GiB 主机 OOM 怎么办？**  
初始化脚本 `deploy/sql/bootstrap_opengauss.sh` 会创建 `DBCOMPATIBILITY = 'PG'` 业务库，并通过 `OTHER_PG_CONF` 将内存限制为 `shared_buffers=256MB`、`max_process_memory=3GB` 与 `mem_limit: 3g`。如果旧数据卷曾以错误配置初始化，先执行 `down -v` 清理旧卷后再启动基础设施。

**Q4：RabbitMQ 报 `406 PRECONDITION_FAILED` 怎么办？**  
发布端（`problem-submission`）与消费端（`judge-worker`）声明交换机和队列的参数必须完全一致，不要单独在一侧增加死信队列等额外参数。

**Q5：没有外网或 API Key，如何完整体验 AI 诊断流程？**  
在 `.env` 中设置 `LLM_MOCK_MODE=true`，然后重建 `ai-agent` 容器：  
`docker compose -f deploy/docker-compose.app.yml --env-file .env up -d --force-recreate ai-agent`。  
该模式下仍会真实调用 `judge-worker` 的 `dry-run` 接口完成沙箱验证。
