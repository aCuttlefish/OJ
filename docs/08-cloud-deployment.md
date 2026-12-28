# 08 华为云双节点部署文档

线上环境将面向学生的 Web 服务与高负载判题进程分配到两台华为云 FlexusX 实例。本文给出部署记录、复现步骤和运维验证方法。示例私网地址取自本次环境，复现时按实际 VPC 地址替换。单机部署与各镜像封装过程见 [05 Docker 容器化部署文档](05-deployment-guide.md)。

## 1. 节点规划与通信路径

| 节点 | 实例与私网地址 | 部署内容 | 默认容器数 |
| --- | --- | --- | --- |
| ECS-1 业务与监控 | `ecs-23cd-0001`，`192.168.11.39` | 前端、网关、题库提交、AI 诊断、openGauss、Redis、RabbitMQ、Nacos、Prometheus、Grafana | 10 |
| ECS-2 判题 | `ecs-23cd-0002`，`192.168.4.73` | 1 个 `judge-lb` 和 2 个 `judge-worker` | 3 |

两台主机均为 4 vCPU、8 GiB 内存，运行 Ubuntu 22.04 LTS。复现时让两台主机的私网地址双向可达。下图为华为云控制台的实例运行记录。

![云端两台 FlexusX 实例的规格和运行状态](images/cloud-20261228/ecs_list.png)

**正式判题**由 ECS-1 的题库提交服务发布消息，ECS-2 的各个 worker 从 RabbitMQ 竞争消费。worker 通过内部 HTTP 接口获取测试用例并回写判题结果。

**AI 试跑与指标采集**通过 ECS-2 的 [judge-lb](../deploy/nginx/judge-lb.conf) 访问 worker。Nginx 使用 Docker DNS 解析可用容器地址，代理 `/internal/v1/judge/dry-run`、`/health` 和 `/metrics`。判题副本变动时，调用方仍访问同一个私网入口。

### 安全组与管理入口

| 来源与目标 | TCP 端口 | 用途 |
| --- | --- | --- |
| 浏览器 → ECS-1 | 80 | 课程演示的前端入口 |
| 授权运维终端 → 对应节点 | 22 | SSH 登录和端口转发，限制来源地址 |
| ECS-2 → ECS-1 私网 | 5672、8848、8081 | RabbitMQ、Nacos HTTP、题库内部接口 |
| ECS-1 → ECS-2 私网 | 8083 | AI 试跑、健康检查和 Prometheus 抓取 |
| ECS-1 本机或 SSH 隧道 | 8848、15672、9090、3001 | Nacos、RabbitMQ、Prometheus、Grafana 管理界面 |

Go 服务与 Nacos 的 gRPC 通信使用 9848，双方均在 ECS-1 的容器网络内。云安全组要限制宿主机已映射端口的可达范围。当前 [Nacos 编排](../deploy/docker-compose.infra.yml)关闭鉴权，因此部署时应限制管理端口仅在受控网络中访问。下文使用 SSH 隧道访问管理界面。

## 2. 准备主机与工程

两台主机均需安装 Docker Engine、Buildx 和 Compose 插件。项目记录的版本为 Engine 29.8.2、Compose v5.5.1。以下示例适用于能访问软件源的全新 Ubuntu 22.04 主机，在有系统管理权限的终端执行。已有环境可直接核对版本，无外网主机需预装相同工具或通过内网软件源安装。

```bash
apt-get update
apt-get install -y ca-certificates curl gnupg git
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://mirrors.huaweicloud.com/docker-ce/linux/ubuntu/gpg | gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://mirrors.huaweicloud.com/docker-ce/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
docker --version
docker compose version
```

两台节点使用同一份源码和编排配置。可将 [05 第 2 节](05-deployment-guide.md) 的同一份源码归档解压到两台主机，使项目根目录为 `/opt/oj-microservices`。也可在能访问 GitHub 的主机克隆，并核对两台的提交号。

```bash
git clone --branch main https://github.com/aCuttlefish/OJ.git /opt/oj-microservices
cd /opt/oj-microservices
git rev-parse HEAD
```

两台主机分别管理运行时的 `.env`。判题节点不需要模型密钥、数据库密码和 JWT 签名密钥。

## 3. 部署 ECS-1

### 3.1 设置业务服务与监控配置

```bash
cd /opt/oj-microservices
test -f .env || cp .env.example .env
chmod 600 .env
```

根据下表编辑 ECS-1 的 `.env`。先设置独立的 `OPENGAUSS_PASSWORD`、`REDIS_PASSWORD`、`RABBITMQ_PASSWORD`、`JWT_SECRET`、`GRAFANA_PASSWORD` 和 `INTERNAL_API_TOKEN`。不在截图或源码中展示实际值。

| 变量 | 本环境使用的配置 | 作用 |
| --- | --- | --- |
| `FRONTEND_PORT` | `80` | 将宿主机 80 映射至前端 Nginx |
| `DISCOVERY_MODE` | `nacos` | 让各服务解析跨节点地址 |
| `ECS1_REGISTER_IP` | `192.168.11.39` | 注册 ECS-1 私网地址，供 ECS-2 访问题库服务 |
| `PROMETHEUS_CONFIG` | `./prometheus/prometheus.cloud.yml` | 选择按云端公共判题入口采集的配置，路径相对于编排文件目录 |
| `LLM_MOCK_MODE`、`LLM_DEFAULT_PROVIDER` | `false`、`deepseek` | 真实模型演示另填 `LLM_API_KEY`，无密钥时可改用 Mock 并注明模式 |

在首次部署时将 [云端 Prometheus 配置](../deploy/prometheus/prometheus.cloud.yml) 中的占位符替换为 ECS-2 私网 IP。已有部署应核对实际目标地址。

```bash
sed -i 's/<ECS2_PRIVATE_IP>/192.168.4.73/g' deploy/prometheus/prometheus.cloud.yml
grep '8083' deploy/prometheus/prometheus.cloud.yml
```

### 3.2 启动业务节点

```bash
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml --env-file .env ps
```

待四项基础设施均为 `healthy` 后启动业务应用与监控。设置 `--scale judge-worker=0`，让 ECS-1 不运行判题副本。后续整套重建也要保留此参数。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build --scale judge-worker=0
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env ps -a
```

## 4. 部署 ECS-2 与交付镜像

### 4.1 判题节点的配置

在 ECS-2 的仓库根目录创建仅供判题节点使用的 `.env`，限制为文件所有者可读写。以下列出网络及镜像参数。另通过受控方式填入与 ECS-1 一致的 `INTERNAL_API_TOKEN`、`RABBITMQ_USER`、`RABBITMQ_PASSWORD`。若改过队列、交换机、虚拟主机、端口、命名空间或分组，也要同步对应配置。

```env
ECS1_PRIVATE_IP=192.168.11.39
ECS2_PRIVATE_IP=192.168.4.73
DISCOVERY_MODE=nacos
NACOS_GROUP=DEFAULT_GROUP
NACOS_NAMESPACE=
IMAGE_REGISTRY=
IMAGE_TAG=v1.0
```

[判题节点编排](../deploy/docker-compose.judge-node.yml)使用 ECS-1 私网地址访问 RabbitMQ、Nacos 和题库服务。所有 worker 注册同一个 ECS-2 私网入口。编排显式关闭副本退出时的注销操作，避免缩容时移除其他副本共用的注册记录。

以下三条路径按环境选用。默认使用方式 A。方式 B、C 说明镜像如何传递到另一台机器。

### 4.2 方式 A　直接构建

当 ECS-2 可以下载基础镜像与软件包时，在 ECS-2 执行以下命令。

```bash
cd /opt/oj-microservices
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --build --scale judge-worker=2
```

### 4.3 方式 B　发布到华为云 SWR，再按版本拉取

以下为发布示例。构建端和目标节点均需能访问所选镜像仓库。先在 SWR 创建组织和仓库，按控制台提供的登录方式分别完成认证，不展示登录指令中的凭据。构建端在项目根目录输入控制台显示的仓库前缀，例如“域名/组织名”，不带协议和末尾斜杠。选择一个尚未使用的发布标签。

```bash
read -r -p 'SWR 仓库前缀（域名/组织名） ' SWR_PREFIX
read -r -p '发布标签 ' RELEASE_TAG
docker build -t "judge-worker:${RELEASE_TAG}" services/judge-worker
docker tag "judge-worker:${RELEASE_TAG}" "${SWR_PREFIX}/judge-worker:${RELEASE_TAG}"
docker push "${SWR_PREFIX}/judge-worker:${RELEASE_TAG}"
```

记录推送结果中的摘要及 SWR 版本详情。将 ECS-2 的 `.env` 中 `IMAGE_REGISTRY` 和 `IMAGE_TAG` 分别设为上述前缀和标签，再执行下列命令。`judge-lb` 使用独立的 Nginx 镜像，需确保能从镜像源取得或已离线导入。

```bash
cd /opt/oj-microservices
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env pull judge-worker
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --no-build --scale judge-worker=2
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env images
```

下图记录了 12 月 22 日的 SWR 列表。前端、网关、题库和 AI 镜像当时各有 1 个版本，`judge-worker` 为 0 个版本。该记录可用于核对当时的仓库状态，无法据此确认判题镜像已推送和拉取成功。

![12 月 22 日 SWR 仓库中各镜像的版本数](images/cloud-20261222/swr_images.png)

12 月 28 日另用题库服务完成了[离线构建、推送、删除本地镜像、重新拉取及启动验证](evidence/local-20261228/docker/README.md)。该实验使用虚拟机内的临时仓库，未向 SWR 发布镜像，也未更换云端容器。

### 4.4 方式 C　离线传输

ECS-2 无公网出口且无法访问镜像仓库时，在与 ECS-2 处理器架构相同且有网络的构建主机上准备两个镜像。以下使用默认本地名称和标签。

```bash
docker build -t judge-worker:v1.0 services/judge-worker
docker pull nginx:1.25-alpine
docker save judge-worker:v1.0 nginx:1.25-alpine | gzip > oj-judge-images.tar.gz
sha256sum oj-judge-images.tar.gz > oj-judge-images.tar.gz.sha256
```

将压缩包和校验文件传至 ECS-2 的项目根目录，确保 `IMAGE_REGISTRY` 为空且 `IMAGE_TAG=v1.0`。在 ECS-2 执行以下命令，校验通过后再导入并启动。

```bash
cd /opt/oj-microservices
sha256sum -c oj-judge-images.tar.gz.sha256 && docker load -i oj-judge-images.tar.gz
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --no-build --pull never --scale judge-worker=2
```

## 5. 验证双节点部署

### 5.1 容器与健康检查

在 ECS-1 分别查验三个服务及经 VPC 访问的判题入口。下列地址对应第 1 节的端口规划。

```bash
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8081/health
curl -fsS http://127.0.0.1:8082/health
curl -fsS http://192.168.4.73:8083/health
```

在 ECS-2 的仓库根目录逐个核验判题副本。访问负载均衡入口一次只能验证该次请求命中的实例。

```bash
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env ps -a
for id in $(docker compose -f deploy/docker-compose.judge-node.yml --env-file .env ps -q judge-worker)
do
  echo "$id"
  docker exec "$id" python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8083/health',timeout=3).read().decode())"
done
```

下图汇总了双机部署时的 13 个容器及 4 个服务入口的健康响应。ECS-1 运行 10 个容器，ECS-2 运行两个判题副本和一个代理，四个入口在此次检查中均返回 `ok`。

![双机容器状态和四个服务入口的健康响应汇总](images/docker-deploy/02_docker_containers_health.png)

### 5.2 Nacos 注册和动态配置

服务列表显示 4 个服务名，每项各 1 个健康地址。判题服务的地址指向 `ECS2_PRIVATE_IP:8083`，对应共享入口。需要核对实际副本数时查看 ECS-2 的容器列表及 RabbitMQ 消费者。

![Nacos 服务列表显示四个健康的服务入口](images/cloud-20261228/nacos_services.png)

模型配置默认使用 `DEFAULT_GROUP` 下的 `ai-agent-llm.json`。以 `api_key_env` 引用已注入 AI 容器的密钥变量名。服务默认每 5 秒轮询配置。修改后使用已登录账号查询 `GET /api/v1/ai/models`，检查 `config_source` 和默认提供方。热更新配置与替换服务镜像是两种不同的操作。

### 5.3 RabbitMQ 消费与手动扩容

双副本运行时，`oj.judge.queue` 的 Consumers 值为 2。

![判题队列最初有两个消费者](images/cloud-20261228/rabbitmq_consumers.png)

在 ECS-2 的仓库根目录将副本数手动改为 3。每个副本启动一个消费者，`prefetch_count=1` 限制每个消费者尚未确认的消息数。

```bash
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --no-build --pull never --no-recreate --scale judge-worker=3 judge-worker
docker compose -f deploy/docker-compose.judge-node.yml --env-file .env ps judge-worker
```

截图中消费者数增加至 3，说明新副本已连接队列。吞吐量提升由 [04 评估报告](04-evaluation-plan.md) 中的 1、2、4 副本对照实验另行衡量。将命令中的副本数改回 2 可恢复原规模。

![判题队列扩容后有三个消费者](images/cloud-20261228/rabbitmq_scale3.png)

### 5.4 指标采集和功能验证

Prometheus 的四项任务在图中均为 `UP`。云端的 `judge-worker-cloud` 只抓取一个代理地址，连续采集可能落在不同副本。单条计数器曲线不能代表所有判题进程的累计吞吐，评估时需结合队列消费和任务完成记录。Grafana 首次使用时按 [05 第 4 节](05-deployment-guide.md) 配置数据源与看板。

![Prometheus 的四个服务采集目标可达](images/cloud-20261228/prometheus_targets.png)

最后从前端提交一份程序，核对提交编号与最终状态。对错误提交发起诊断，查看工具事件、沙箱输出或降级提示。操作顺序可参考 [05 第 4.4 节的本地联调记录](05-deployment-guide.md)。该记录使用单机进程和 PostgreSQL，云端双节点与 openGauss 环境需独立验收。

## 6. 管理与排错

在运维终端使用已配置的 ECS-1 SSH 别名建立转发。以下示例使用本地高端口，避免与单机环境冲突。

```bash
read -r -p 'ECS-1 SSH 别名或用户@主机 ' ECS1_SSH
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:18848:127.0.0.1:8848 \
  -L 127.0.0.1:25672:127.0.0.1:15672 \
  -L 127.0.0.1:19090:127.0.0.1:9090 \
  -L 127.0.0.1:13001:127.0.0.1:3001 "$ECS1_SSH"
```

保持该终端开启，浏览器访问 [Nacos](http://127.0.0.1:18848/nacos)、[RabbitMQ](http://127.0.0.1:25672)、[Prometheus](http://127.0.0.1:19090/targets) 或 [Grafana](http://127.0.0.1:13001)。如本地端口已占用，只要更换转发参数中的本地端口及浏览器地址。

ECS-1 在仓库根目录重启网关进程时，同时指定两份编排文件。更改环境变量后应重新创建对应容器，单独重启不会加载新值。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env restart gateway-auth
```

| 现象 | 核查顺序 |
| --- | --- |
| 提交长时间处于排队状态 | 核对 ECS-2 消费者数量、RabbitMQ 虚拟主机与队列名，再检查 ECS-2 到 ECS-1 的 5672、8081 连通性和内部令牌配置 |
| 题库可读，AI 试跑超时 | 检查 ECS-2 的 8083、Nacos 注册地址和 worker 健康状态。正式消息消费正常不能单独证明 HTTP 试跑可用 |
| 判题指标显示 DOWN | 检查 Prometheus 实际挂载的配置和目标私网地址，再核对代理的 8083 端口 |
| 数据库初始化报错 | 检查 PG 兼容业务库、初始化脚本日志及旧卷状态。处理已有数据前先备份，避免清空其他组件的数据卷 |
