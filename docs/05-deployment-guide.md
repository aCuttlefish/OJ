# 05 Docker 容器化部署文档

本文档说明 `oj-microservices` 的容器镜像封装策略、Docker Compose 编排设计、本地一键构建启动步骤、镜像与容器实测结果及判题节点横向扩容验证。双节点云服务器与 SWR 镜像仓库部署步骤见 [08 云端部署文档](08-cloud-deployment.md)。

---

## 1. 镜像封装策略与安全加固

所有自研服务均采用独立 `Dockerfile` 封装，生产运行阶段剥离编译工具链并使用非 root 用户运行：

| 服务 | 基础镜像 / 构建方式 | 运行用户 | 容器端口 | 关键安全与资源配置 | 实测镜像体积 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `problem-submission` | `golang:1.22-alpine` -> `alpine:3.19` 多阶段构建 | 非 root (`oj`) | `8081` | 仅打包静态二进制与 CA 证书 | `39.5 MB` |
| `gateway-auth` | `golang:1.22-alpine` -> `alpine:3.19` 多阶段构建 | 非 root | `8080` | 连接池上限与两阶段熔断内置 | `45.2 MB` |
| `frontend` | `node:20-alpine` -> `nginx:1.25-alpine` 多阶段构建 | Nginx | `80` | 本地打包无外链，动态 DNS 解析 + SSE 关闭缓冲 | `76.0 MB` |
| `ai-agent` | `python:3.11-slim` + `.dockerignore` 裁剪 | 非 root | `8082` | 不直连数据库与消息队列，仅通过内部令牌访问下游 | `237 MB` |
| `judge-worker` | `python:3.11-slim` + `g++` + `util-linux(prlimit)` | 非 root (`ojjudge`) | `8083`（仅 `expose`） | `mem_limit: 512m`、`pids_limit: 128`、`no-new-privileges`、无全量 `.env` 挂载 | `577 MB` |

---

## 2. Docker Compose 编排设计

仓库将编排文件按职责拆分为 3 份，共用桥接网络 `oj-net`：

| 编排文件 | 包含组件 | 设计要点 |
| :--- | :--- | :--- |
| `deploy/docker-compose.infra.yml` | OpenGauss 5.0、Redis 7、RabbitMQ 3.13、Nacos 2.3.2 | 均配置健康检查（`healthy`）；OpenGauss 通过 `OTHER_PG_CONF` 限制 `shared_buffers=256MB`、`max_process_memory=3GB` 并挂载 PG 兼容初始化脚本 |
| `deploy/docker-compose.app.yml` | `gateway-auth`、`problem-submission`、`ai-agent`、`judge-worker`、`frontend`、Prometheus、Grafana | 应用服务依赖中间件就绪；`judge-worker` 仅 `expose: ["8083"]` 不绑定宿主机端口，支持 `--scale` 无冲突扩容 |
| `deploy/docker-compose.judge-node.yml` | `judge-lb`（Nginx）+ 多副本 `judge-worker` | 专用于独立判题计算节点；不挂载数据库与 LLM 凭据，由 `judge-lb` 暴露内网 `:8083` 并动态轮询后端副本 |

---

## 3. 本地一键构建与启动

### 3.1 准备环境变量

```bash
cp .env.example .env
```

按需修改 `.env` 中的口令与 `INTERNAL_API_TOKEN`；若无外部大模型 API Key 或处于离线环境，可设置 `LLM_MOCK_MODE=true`（仍会真实调用判题沙箱验证工具闭环）。

### 3.2 分两步启动全栈

```bash
# 第一步：启动基础设施底座（等待约 30~40s 至全部 healthy）
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml ps

# 第二步：构建并启动 4 个微服务、前端与 Prometheus / Grafana
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

### 3.3 默认访问地址

| 服务 | 本地地址 | 说明 |
| :--- | :--- | :--- |
| 前端页面 | `http://localhost:3000` | 由 `.env` 中的 `FRONTEND_PORT` 控制，云端部署设为 `80` |
| API 网关健康检查 | `http://localhost:8080/health` | 检查 OpenGauss 与 Redis 连通性 |
| Nacos 控制台 | `http://localhost:8848/nacos` | 查看 4 个微服务注册与健康状态 |
| RabbitMQ 管理端 | `http://localhost:15672` | 查看 `oj.judge.queue` 堆积与消费者数量 |
| Prometheus / Grafana | `http://localhost:9090` / `http://localhost:3001` | 采集与展示各服务 `/metrics` 指标 |

---

## 4. Docker 镜像与容器运行实测

### 4.1 镜像构建结果

Go 服务采用 Alpine 多阶段构建，镜像体积仅 `39.5 MB` 与 `45.2 MB`；Python 判题镜像内置 `g++` 编译链与 `prlimit`，体积为 `577 MB`：

![Docker 镜像列表与自研服务体积对比](images/docker-deploy/01_docker_images_build.png)

### 4.2 容器运行状态与健康检查

全部 13 个容器稳定运行（其中核心/中间件节点 10 个，独立判题节点 3 个），4 个自研后端服务的 `/health` 端点均返回 `"status": "ok"`：

![双节点容器运行状态与健康检查快照](images/docker-deploy/02_docker_containers_health.png)

---

## 5. 判题容器横向扩容验证

`judge-worker` 在编排中只使用 `expose: ["8083"]` 且消费 RabbitMQ 时锁定 `prefetch_count=1` + Manual Ack，因此无需修改代码或配置即可直接扩容：

```bash
# 单机模式
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3

# 独立判题节点模式
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --scale judge-worker=3
```

扩容至 3 个副本后，RabbitMQ `oj.judge.queue` 的活跃消费者自动从 `2` 增加至 `3`：

![扩容至 3 副本后的 RabbitMQ 消费者状态](images/cloud-20261228/rabbitmq_scale3.png)

---

## 6. 容器化常见排障要点

1. **Nginx 网关重启后报 `502 Bad Gateway`**：默认 `proxy_pass http://gateway-auth:8080` 会缓存旧容器 IP。已在 `frontend/nginx.conf` 配置 `resolver 127.0.0.11 valid=5s ipv6=off;` 并通过变量 `$gateway_upstream` 动态解析。
2. **OpenGauss 空字符串兼容与认证**：`opengauss/opengauss:5.0.0` 默认 A 模式会把 `''` 转为 `NULL`；初始化脚本 `deploy/sql/bootstrap_opengauss.sh` 自动创建 `DBCOMPATIBILITY = 'PG'` 业务库，并使用 `GS_HOST_AUTH_METHOD=md5` 兼容 Go `lib/pq`。
3. **OpenGauss 健康检查与内存控制**：非交互 shell 下需确保 `gsql` 路径与认证参数生效；8GB 内存主机需保持 `shared_buffers = 256MB`、`max_process_memory = 3GB` 与 `mem_limit: 3g` 防止 OOM。
4. **RabbitMQ 队列参数一致**：Go 发布端与 Python 消费端必须使用完全一致的交换机/队列声明参数（无额外死信参数），否则会触发 `406 PRECONDITION_FAILED`。
