# 05 Docker 容器化部署

我们把 OJ 拆成五个可以单独构建的应用。前端、网关、题库与提交服务、AI 调试助手部署在华为云 ECS-1，判题服务部署在 ECS-2。两台主机使用同一份项目源码，各自在本机构建需要的镜像。

## 1. 打包前端、后端和部署文件

我们从 [`d3c758d2` 版本](https://github.com/aCuttlefish/OJ/tree/d3c758d2ead995197b43a67e885e399c7384cd46)重新打包，生成 `oj-d3c758d2.tar`。包里有 31 个前端文件、98 个后端文件和 9 个部署文件，包含五份 Dockerfile 和三份 Compose 编排。服务器上的运行配置单独保留，密钥和 `.env` 不随源码分发。

![在本地终端打包项目，查看归档清单并逐项校验解压结果](部署实拍/22-部署源码打包与校验.png)

**图 1　部署包生成与校验。** 12 月 28 日 20:54，我们将归档解压到空目录，再按文件路径与原源码逐一比对。图末的 `138 OK` 表示全部文件内容一致。整包的 SHA-256 以 `62d80f96b99e` 开头，可用于核对传到两台主机的是否为同一份文件。[打包程序](../deploy/release/pack.py)

## 2. 从源码生成五个镜像

第一次上云时，我们把工程放在两台主机的 `/opt/oj-microservices` 目录，在启动编排时用 `--build` 就地构建。下面按实际部署位置列出每个镜像如何生成，以及容器启动后运行的程序。

| 节点 | 镜像与构建文件 | 从源码到容器 |
| --- | --- | --- |
| ECS-1 | [frontend](../frontend/Dockerfile) | Node 20 执行 `npm run build`，把生成的 `dist` 复制到 Nginx，提供页面并转发接口请求。 |
| ECS-1 | [gateway-auth](../services/gateway-auth/Dockerfile) | 用 Go 1.22 编译网关，把可执行文件复制到 Alpine，启动后监听 8080。 |
| ECS-1 | [problem-submission](../services/problem-submission/Dockerfile) | 单独编译题库与提交服务，在 Alpine 中以普通用户运行，监听 8081。 |
| ECS-1 | [ai-agent](../services/ai-agent/Dockerfile) | 在 Python 3.11 中安装依赖、复制应用，由 Uvicorn 在 8082 启动调试助手。 |
| ECS-2 | [judge-worker](../services/judge-worker/Dockerfile) | 安装 Python、`g++` 和 `prlimit`。多个副本使用同一个镜像，分别在容器内监听 8083。 |

网关和题库在构建阶段就完成了编译，运行镜像里无需保留 Go 编译器。判题服务收到学生提交后还要现场编译 C++ 程序，所以我们将 `g++` 一起装进判题镜像。

## 3. 用 Compose 启动服务

ECS-1 先通过[基础设施编排](../deploy/docker-compose.infra.yml)启动 openGauss、Redis、RabbitMQ 和 Nacos。首次初始化时，openGauss 5.0.0 不支持 `accept_empty_str` 设置，数据库容器反复重启。提交表又需要保留空字符串，我们在[初始化脚本](../deploy/sql/bootstrap_opengauss.sh)中跳过该设置，并创建 PG 兼容的业务库。健康检查使用业务账号查询 `problems` 表，确保题库已经可以读取。

随后我们在 ECS-1 合并[应用编排](../deploy/docker-compose.app.yml)，启动四个应用和监控组件，将本机判题副本数设为 0。ECS-2 使用[判题节点编排](../deploy/docker-compose.judge-node.yml)启动两个判题副本，由同一个 Nginx 代理接收试跑请求。两台主机的启动命令、服务注册和公网访问结果见 [08 华为云双节点部署](08-华为云双节点部署.md)。

本组的[双节点更新脚本](../deploy/release/README.md)将镜像构建与应用切换分成两步。两台主机都构建成功后，才按原有编排替换应用容器。课程录屏中另行演示的[本地镜像推送与回读](evidence/local-20261228/docker/README.md)在隔离环境中完成，云主机直接使用各自构建的镜像。
