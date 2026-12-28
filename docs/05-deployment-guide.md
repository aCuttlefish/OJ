# 05 Docker 容器化部署文档

本文档说明 `oj-microservices` 的容器镜像规格、本地 Docker Compose 部署、横向扩容与常见排错。华为云双节点部署见 [08 云端部署文档](08-cloud-deployment.md)。

---

## 1. 环境要求

- Linux / macOS / Windows（WSL 2），建议至少 4 vCPU、8 GiB 内存
- Docker Engine 与 Docker Compose v2
- Git

---

## 2. 镜像规格

所有自研服务均采用独立 `Dockerfile` 构建，运行时使用非 root 用户并限制容器权限：

| 服务 | 基础镜像 | 运行用户 | 端口 | 实测体积 | 安全与资源说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `problem-submission` | `golang:1.22-alpine` -> `alpine:3.19` | `oj` | `8081` | `39.5 MB` | 多阶段构建，仅含静态二进制与 CA 证书 |
| `gateway-auth` | `golang:1.22-alpine` -> `alpine:3.19` | 非 root | `8080` | `45.2 MB` | 多阶段构建，内置连接池上限与熔断器 |
| `frontend` | `node:20-alpine` -> `nginx:1.25-alpine` | Nginx | `80` | `76.0 MB` | 无外部 CDN 依赖，动态 DNS 解析与无缓冲 SSE |
| `ai-agent` | `python:3.11-slim` | 非 root | `8082` | `237 MB` | 不直连数据库与消息队列，仅通过内部令牌调用下游 |
| `judge-worker` | `python:3.11-slim` + `g++` + `prlimit` | `ojjudge` | `8083`（仅 `expose`） | `577 MB` | `mem_limit: 512m`、`pids_limit: 128`、`no-new-privileges` |

![Docker 镜像列表与自研服务体积对比](images/docker-deploy/01_docker_images_build.png)

---

## 3. 本地部署步骤

### 3.1 准备配置

```bash
cp .env.example .env
```

按需修改口令与 `INTERNAL_API_TOKEN`。无大模型 API Key 或离线环境下，设置 `LLM_MOCK_MODE=true`（仍会真实调用 `judge-worker` 试运行接口）。

### 3.2 启动服务

```bash
# 1. 启动基础设施（OpenGauss、Redis、RabbitMQ、Nacos，等待约 30~40s 至全部 healthy）
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml ps

# 2. 构建并启动应用与监控
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

### 3.3 默认访问地址

| 服务 | 地址 | 说明 |
| :--- | :--- | :--- |
| 前端 | `http://localhost:3000` | 由 `FRONTEND_PORT` 控制，云端设为 `80` |
| API 网关健康检查 | `http://localhost:8080/health` | 检查 OpenGauss 与 Redis |
| Nacos | `http://localhost:8848/nacos` | 查看服务注册与健康实例 |
| RabbitMQ | `http://localhost:15672` | 查看 `oj.judge.queue` 与消费者数量 |
| Prometheus / Grafana | `http://localhost:9090` / `http://localhost:3001` | 监控指标采集与看板 |

---

## 4. 验证与横向扩容

### 4.1 运行状态与健康检查

全部容器正常启动后，4 个后端服务 `/health` 均返回 `"status": "ok"`：

![双节点容器运行状态与健康检查快照](images/docker-deploy/02_docker_containers_health.png)

### 4.2 判题服务横向扩容

`judge-worker` 不绑定宿主机端口（仅 `expose: ["8083"]`），配合 RabbitMQ `prefetch_count=1` 与 Manual Ack，可直接扩缩容：

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3
```

扩容至 3 副本后，`oj.judge.queue` 消费者自动增至 `3`：

![扩容至 3 副本后的 RabbitMQ 消费者状态](images/cloud-20261228/rabbitmq_scale3.png)

---

## 5. 常见问题

1. **Nginx 在网关重建后报 `502 Bad Gateway`**：已在 `frontend/nginx.conf` 中配置 `resolver 127.0.0.11 valid=5s ipv6=off;` 并用变量 `proxy_pass $gateway_upstream` 动态解析容器 IP。
2. **OpenGauss 空串报错或 8 GiB 主机 OOM**：初始化脚本 `deploy/sql/bootstrap_opengauss.sh` 创建 `DBCOMPATIBILITY = 'PG'` 业务库；`OTHER_PG_CONF` 限制 `shared_buffers=256MB`、`max_process_memory=3GB` 与 `mem_limit: 3g`。
3. **RabbitMQ `406 PRECONDITION_FAILED`**：发布端与消费端必须保持完全一致的交换机/队列声明参数，不可单方面添加死信参数。
4. **离线环境调试 AI 诊断**：在 `.env` 中设置 `LLM_MOCK_MODE=true` 后重建 `ai-agent` 容器。
