# 08 云端部署文档

本文档记录 `oj-microservices` 在两台华为云 FlexusX Ubuntu 22.04 服务器上的实际部署步骤、端口规划、验证方法与常见排错。本地单机部署见 [05 Docker 容器化部署文档](05-deployment-guide.md)。

---

## 1. 环境要求

- 2 台位于同一 VPC 与子网的 Ubuntu 22.04 服务器（推荐 4 vCPU / 8 GiB RAM，40 GiB 系统盘）
- Docker Engine `29.8.2` 及 Docker Compose `v5.5.1`（或任意兼容 Compose v2 的版本）
- 主节点具备公网出口（用于拉取镜像与调用大模型 API）

---

## 2. 节点与端口规划

### 2.1 主机分配

| 节点 | 实例名 | 公网 IP | 私网 IP | 部署目录 | 运行服务 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| ECS-1 | `ecs-23cd-0001` | `124.70.82.110` | `192.168.11.39` | `/opt/oj-microservices` | `frontend`、`gateway-auth`、`problem-submission`、`ai-agent`、OpenGauss、Redis、RabbitMQ、Nacos、Prometheus、Grafana（10 容器） |
| ECS-2 | `ecs-23cd-0002` | `120.46.200.69` | `192.168.4.73` | `/opt/oj-microservices` | `judge-lb`、`judge-worker` × 2（3 容器） |

![华为云 ECS 实例列表](images/cloud-20261228/ecs_list.png)

### 2.2 安全组端口

| 方向 / 范围 | 端口 | 用途 |
| :--- | :--- | :--- |
| 公网入方向 | `80` | 前端访问入口（`http://124.70.82.110/`） |
| 公网入方向 | `22` | SSH 运维 |
| VPC 内网互通 | `5672`、`8848`、`9848`、`8081`、`8083` | RabbitMQ、Nacos、题库内部接口、`judge-lb` |
| 控制台管理 | `8848`、`15672`、`9090`、`3001` | 推荐通过 SSH 端口转发访问；临时验收时可按需放行公网 |

---

## 3. 安装 Docker（两台节点执行）

```bash
apt-get update -y && apt-get install -y ca-certificates curl gnupg lsb-release
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://mirrors.huaweicloud.com/docker-ce/linux/ubuntu/gpg | gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://mirrors.huaweicloud.com/docker-ce/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update -y && apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

配置镜像加速与日志轮转（`/etc/docker/daemon.json`）：

```json
{
  "registry-mirrors": [
    "https://docker.1ms.run",
    "https://docker.m.daocloud.io"
  ],
  "log-driver": "json-file",
  "log-opts": { "max-size": "20m", "max-file": "3" }
}
```

```bash
systemctl enable docker && systemctl restart docker
docker --version && docker compose version
```

---

## 4. 部署主节点 ECS-1（`124.70.82.110`）

1. **拉取代码并创建环境文件**

```bash
git clone https://github.com/aCuttlefish/OJ.git /opt/oj-microservices
cd /opt/oj-microservices
cp .env.example .env && chmod 640 .env
```

2. **修改 `.env` 中的关键项**

| 变量 | 值 | 说明 |
| :--- | :--- | :--- |
| `FRONTEND_PORT` | `80` | 前端直接监听 80 端口 |
| `ECS1_REGISTER_IP` | `192.168.11.39` | 供 ECS-2 通过 Nacos 发现 `problem-submission` |
| `PROMETHEUS_CONFIG` | `./prometheus/prometheus.cloud.yml` | 跨节点采集 ECS-2 指标 |
| `LLM_MOCK_MODE` / `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | `false` / `https://api.deepseek.com/v1` / `deepseek-chat` / `<密钥>` | 接入 DeepSeek API |
| `OPENGAUSS_PASSWORD` / `RABBITMQ_PASSWORD` / `JWT_SECRET` / `INTERNAL_API_TOKEN` | `<生产密钥>` | 禁止使用默认值 |

3. **更新 Prometheus 目标地址**

```bash
sed -i 's/<ECS2_PRIVATE_IP>/192.168.4.73/g' deploy/prometheus/prometheus.cloud.yml
```

4. **启动中间件与业务服务**

```bash
# 先启动基础设施并确认全部 healthy
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml --env-file .env ps

# 启动应用与监控（--scale judge-worker=0，判题任务交由 ECS-2 执行）
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build --scale judge-worker=0
```

---

## 5. 部署判题节点 ECS-2（`120.46.200.69`）

1. **同步代码与环境文件**

将仓库同步至 `/opt/oj-microservices`，保持 `INTERNAL_API_TOKEN`、`RABBITMQ_*`、`DISCOVERY_MODE`、`NACOS_GROUP`、`NACOS_NAMESPACE` 与 ECS-1 一致，并设置：

```env
ECS1_PRIVATE_IP=192.168.11.39
ECS2_PRIVATE_IP=192.168.4.73
NACOS_DEREGISTER_ON_EXIT=false
```

2. **启动判题服务**

```bash
cd /opt/oj-microservices
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --build --scale judge-worker=2
```

> 若 ECS-2 无公网出口，在 ECS-1 构建后使用 `docker save judge-worker:v1.0 | gzip > judge-worker.tar.gz`，经 `scp` 传至 ECS-2 并 `docker load -i judge-worker.tar.gz`，再去掉 `--build` 启动。也可推送至华为云 SWR 镜像仓库后在 ECS-2 执行 `docker compose pull`：
>
> ![华为云 SWR 镜像仓库](images/cloud-20261222/swr_images.png)

---

## 6. 验证部署

### 6.1 容器状态与健康检查

13 个容器均正常运行，4 个后端服务 `/health` 返回 `"status": "ok"`：

![双节点容器运行状态与健康检查快照](images/docker-deploy/02_docker_containers_health.png)

### 6.2 Nacos 服务注册与动态配置

4 个微服务均已注册至 `DEFAULT_GROUP`，健康实例数均为 `1`；同时可在 Nacos 配置管理中维护 `ai-agent-llm.json`（`DEFAULT_GROUP`），通过 `api_key_env` 引用环境变量名实现 `ai-agent` 默认模型的零重启热更新：

![Nacos 服务列表](images/cloud-20261228/nacos_services.png)

### 6.3 RabbitMQ 队列与判题扩容

默认 2 副本运行时 `oj.judge.queue` 保持 `2` 个消费者：

![RabbitMQ 2 副本消费者状态](images/cloud-20261228/rabbitmq_consumers.png)

将 ECS-2 扩容至 3 副本后，消费者自动增至 `3`：

![RabbitMQ 3 副本扩容消费者状态](images/cloud-20261228/rabbitmq_scale3.png)

### 6.4 Prometheus 监控目标

ECS-1 本地服务与 ECS-2 判题节点（`192.168.4.73:8083`）全部为 `UP`：

![Prometheus 监控目标状态](images/cloud-20261228/prometheus_targets.png)

---

## 7. 运维与常见问题

### 常用命令

```bash
# SSH 端口转发访问管理台（推荐）
ssh -N -L 8848:127.0.0.1:8848 -L 15672:127.0.0.1:15672 -L 9090:127.0.0.1:9090 -L 3001:127.0.0.1:3001 root@124.70.82.110

# ECS-2 调整判题副本数
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --no-recreate --scale judge-worker=3 judge-worker

# ECS-1 重启单个服务
docker compose -f deploy/docker-compose.app.yml --env-file .env restart gateway-auth
```

### 常见问题

**Q1：Docker Hub 拉取镜像超时怎么办？**  
确认 `/etc/docker/daemon.json` 已配置可用镜像加速源，然后执行 `systemctl daemon-reload && systemctl restart docker` 后重试拉取。

**Q2：OpenGauss 提示兼容模式错误或空字符串写入失败怎么办？**  
首次启动时由 `deploy/sql/bootstrap_opengauss.sh` 自动创建 `DBCOMPATIBILITY = 'PG'` 数据库，并配置 `GS_HOST_AUTH_METHOD=md5` 兼容 Go `lib/pq`。若旧数据卷曾以错误参数初始化，需清理旧数据卷（`docker compose down -v`）后重新启动。

**Q3：ECS-2 没有公网出口，无法执行 `--build` 怎么办？**  
在具备公网的 ECS-1 或本地构建完成后，执行 `docker save judge-worker:v1.0 | gzip > judge-worker.tar.gz`，通过 `scp` 传至 ECS-2 执行 `docker load -i judge-worker.tar.gz`，再去掉 `--build` 启动；也可推送至华为云 SWR 后在 ECS-2 执行 `docker compose pull`。

**Q4：修改 Nacos 的 `ai-agent-llm.json` 后未立即生效怎么办？**  
`ai-agent` 默认每 5 秒轮询一次 Nacos 配置；请检查 Data ID（`ai-agent-llm.json`）、Group（`DEFAULT_GROUP`）与 JSON 语法是否正确，并确认 `api_key_env` 指向的环境变量已注入 `oj-ai-agent` 容器。可通过 `GET /api/v1/ai/models` 查看 `config_source` 是否为 `nacos`。
