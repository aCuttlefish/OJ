# 08 云端部署文档（华为云双节点 + SWR）

本文档记录 `oj-microservices` 在华为云双节点 FlexusX 主机与容器镜像服务（SWR）上的部署拓扑、安全组配置、分节点启动命令及运行监控验证截图。本地容器化与镜像封装细节见 [05 Docker 容器化部署文档](05-deployment-guide.md)。

---

## 1. 云端双节点架构与主机规格

两台云服务器位于华为云 **华北-北京四 可用区 7**，同属一个 VPC 与子网，内网低延迟互通；公网用户通过 ECS-1 的 `80` 端口访问前端入口，ECS-2 作为独立算力节点运行判题沙箱且不持有任何数据库或大模型密钥。

| 节点 | 实例名 | 规格 / 系统 | 公网 EIP | VPC 内网 IP | 运行容器 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| ECS-1 | `ecs-23cd-0001` | FlexusX 4C / 8GiB，Ubuntu 22.04 | `124.70.82.110` | `192.168.11.39` | `frontend`、`gateway-auth`、`problem-submission`、`ai-agent`（接入 DeepSeek）、OpenGauss、Redis、RabbitMQ、Nacos、Prometheus、Grafana（10 个容器） |
| ECS-2 | `ecs-23cd-0002` | FlexusX 4C / 8GiB，Ubuntu 22.04 | `120.46.200.69` | `192.168.4.73` | `judge-lb`（Nginx :8083）+ `judge-worker` × 2（3 个容器） |

![华为云双节点 ECS 控制台](images/cloud-20261228/ecs_list.png)

---

## 2. VPC 网络与安全组配置

- **同安全组内网互通**：ECS-1 与 ECS-2 之间放通 VPC 内网流量，覆盖 RabbitMQ（`5672`）、Nacos（`8848` / `9848`）、题库内部接口（`8081`）及判题负载均衡端口（`8083`）。
- **公网业务入口**：对公网开放 TCP `80`（前端 Nginx）与 `22`（SSH 运维）。
- **监控控制台访问**：
  - 常规生产环境建议仅通过 SSH 隧道在本地安全访问控制台：
    ```bash
    ssh -N -L 8848:127.0.0.1:8848 -L 15672:127.0.0.1:15672 -L 9090:127.0.0.1:9090 -L 3001:127.0.0.1:3001 root@124.70.82.110
    ```
  - 临时验收验证窗口如需公网直连控制台核查，可在安全组入方向按需放通 `8848`、`15672`、`9090`、`3001`，核验完成后收回。

---

## 3. 华为云 SWR 镜像构建与推送

在华为云 SWR 创建组织 `bit-oj`，构建并推送 5 个自研服务镜像：

```bash
docker login -u <region>@<AK> -p <login_key> swr.cn-north-4.myhuaweicloud.com

for svc in gateway-auth problem-submission ai-agent judge-worker; do
  docker build -t swr.cn-north-4.myhuaweicloud.com/bit-oj/${svc}:v1.0 ./services/${svc}
  docker push swr.cn-north-4.myhuaweicloud.com/bit-oj/${svc}:v1.0
done

docker build -t swr.cn-north-4.myhuaweicloud.com/bit-oj/frontend:v1.0 ./frontend
docker push swr.cn-north-4.myhuaweicloud.com/bit-oj/frontend:v1.0
```

推送完成后在 SWR 控制台可见全部 5 个自研镜像仓库：

![华为云 SWR 容器镜像仓库](images/cloud-20261222/swr_images.png)

---

## 4. 双机分节点启动配置

### 4.1 ECS-1（核心控制与数据节点）

在 `.env` 中设置关键配置（权限设为 `chmod 640 .env`）：
- `FRONTEND_PORT=80`
- `ECS1_REGISTER_IP=192.168.11.39`
- `PROMETHEUS_CONFIG=./prometheus/prometheus.cloud.yml`（将 `<ECS2_PRIVATE_IP>` 替换为 `192.168.4.73`）
- `LLM_MOCK_MODE=false`、`LLM_BASE_URL=https://api.deepseek.com/v1`、`LLM_MODEL=deepseek-chat`（密钥由 `.env` 注入）

启动中间件与核心应用（`--scale judge-worker=0`，将判题任务全部交给 ECS-2）：

```bash
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env pull
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=0
```

### 4.2 ECS-2（独立判题计算节点）

确保 `INTERNAL_API_TOKEN`、`RABBITMQ_*`、`DISCOVERY_MODE`、`NACOS_GROUP`、`NACOS_NAMESPACE` 与 ECS-1 一致，并配置：
- `ECS1_PRIVATE_IP=192.168.11.39`
- `ECS2_PRIVATE_IP=192.168.4.73`
- `NACOS_DEREGISTER_ON_EXIT=false`（共享 IP 多副本退出时不误摘除整组实例）

启动判题负载均衡器与 2 个判题副本：

```bash
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env pull
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --scale judge-worker=2
```

---

## 5. 云端运行状态与监控验证

以下浏览器截图均包含完整地址栏与系统时间，记录当前线上集群运行状态。

### 5.1 Nacos 服务注册与发现

4 个微服务（`gateway-auth`、`problem-submission`、`ai-agent`、`judge-worker`）均已注册到 `DEFAULT_GROUP` 且健康实例数正常：

![Nacos 服务列表](images/cloud-20261228/nacos_services.png)

### 5.2 RabbitMQ 判题队列与弹性扩容

默认双副本运行时，`oj.judge.queue`（`durable=true`）稳定保持 `2` 个消费者连接（对应 ECS-2 的两个 `judge-worker` 副本）：

![RabbitMQ 2 副本消费者状态](images/cloud-20261228/rabbitmq_consumers.png)

在 ECS-2 执行 `--scale judge-worker=3` 扩容后，无需修改任何配置，`oj.judge.queue` 消费者实时增至 `3`：

![RabbitMQ 3 副本扩容消费者状态](images/cloud-20261228/rabbitmq_scale3.png)

### 5.3 Prometheus 跨节点指标采集

Prometheus 使用 `prometheus.cloud.yml` 跨 VPC 内网同时抓取 ECS-1 的 3 个业务服务与 ECS-2 `judge-lb:8083` 的判题指标，所有 Target 均为 `UP`：

![Prometheus 监控目标状态](images/cloud-20261228/prometheus_targets.png)

### 5.4 双节点容器快照与健康检查

ECS-1 10 个容器与 ECS-2 3 个容器全部处于运行态，4 个微服务 `/health` 均返回 `ok`：

![ECS-1 与 ECS-2 容器状态与健康检查](images/docker-deploy/02_docker_containers_health.png)

---

## 6. 云端部署排错与兼容性记录

1. **Docker Hub 拉取受限**：配置华为云 SWR 镜像加速器与备用镜像源拉取基础镜像，并将冷门镜像重新 `docker tag` 至官方名称。
2. **OpenGauss 5.0 空串与驱动兼容**：`opengauss/opengauss:5.0.0` 默认 A 模式不兼容空串写入，由 `deploy/sql/bootstrap_opengauss.sh` 自动创建 PG 兼容模式库并以 `md5` 认证方式对接 Go `lib/pq`。
3. **跨节点负载均衡与 DNS 动态解析**：ECS-2 通过 `judge-lb`（Nginx）代理多副本 `judge-worker`，结合 Docker 内置 DNS `127.0.0.11` 动态解析容器 IP，避免增减副本或重建容器时出现转发失效。
4. **ECS-2 无公网出口注意事项**：ECS-2 无法直接访问外网拉取 PyPI 或 apt 包，判题镜像需在具备外网环境的节点或构建机完成打包后通过 SWR / `docker save` 分发，运行期通过 VPC 内网访问 ECS-1 即可。
