# 题库与提交服务源码结构

彭启诚负责 `problem-submission`，默认监听 `8081`。网关把题库和提交请求转到这里。服务用 OpenGauss 保存题目与提交记录，通过 RabbitMQ 交给判题机执行，并向 AI Agent 提供诊断所需的上下文。

## 服务目录

```text
services/problem-submission/
├── cmd/server/
│   └── main.go               启动 HTTP 服务、连接依赖、处理停机
├── internal/
│   ├── api/
│   │   ├── api.go            注册路由、校验身份、统一响应与请求 ID
│   │   ├── problems.go       题目列表、详情、管理员建题、内部取用例
│   │   ├── submissions.go    提交代码、查历史和详情、接收判题结果
│   │   ├── monitor.go        健康检查和 Prometheus 指标
│   │   └── api_test.go       用 httptest 检查接口、鉴权和监控
│   ├── config/
│   │   ├── config.go         读取环境变量、检查配置、构造连接地址
│   │   └── config_test.go    覆盖默认值、特殊字符和非法配置
│   ├── discovery/
│   │   ├── discovery.go      Nacos 实例注册、失败重试和退出注销
│   │   └── discovery_test.go 检查重试及注销时使用的实例参数
│   ├── model/
│   │   └── model.go          公共与内部数据结构、判题消息、终态判断
│   ├── service/
│   │   ├── service.go        缓存、幂等、数据库写入与任务投递
│   │   └── service_test.go   检查缓存过期、幂等锁和失败处理
│   ├── repo/
│   │   ├── problem.go        读写题目，分别读取样例与隐藏用例
│   │   ├── submission.go     写入提交、分页查询、联表查询、条件更新
│   │   └── repo_test.go      检查查询字段、结果转换和状态更新
│   └── mq/
│       ├── publisher.go      声明队列、发布任务、等待确认、断线重连
│       └── publisher_test.go 检查消息发布与确认逻辑
├── Dockerfile                多阶段构建服务镜像
├── .dockerignore             排除构建时无需发送的文件
├── go.mod                    Go 模块和依赖版本
├── go.sum                    依赖校验值
├── README.md                 启动和联调说明
├── SOURCE_STRUCTURE.md       源码结构与阅读顺序
└── DEFENSE_QA.md             答辩问答与排查步骤
```

## 从一次请求读懂代码

| 场景 | 建议阅读顺序 | 需要看清的细节 |
| --- | --- | --- |
| 查看题目 | [题库接口](internal/api/problems.go) → [业务逻辑](internal/service/service.go) → [题库查询](internal/repo/problem.go) | 公开详情只读取 `sample_cases_json`。完整的 `test_cases_json` 由独立查询读取。 |
| 提交代码 | [提交接口](internal/api/submissions.go) → [Submit](internal/service/service.go) → [InsertSubmission](internal/repo/submission.go) → [Publish](internal/mq/publisher.go) | 业务层申请幂等锁，数据库生成提交 ID，发布器等待 RabbitMQ 确认后才向客户端返回 `202`。 |
| 判题回写 | [内部路由](internal/api/api.go) → [回写校验](internal/api/submissions.go) → [Update](internal/repo/submission.go) → [缓存失效](internal/service/service.go) | `JUDGING` 只改状态和更新时间。终态落库后删除旧缓存，下次查询再写入完整详情。 |
| AI 取上下文 | [内部路由](internal/api/api.go) → [Detail](internal/repo/submission.go) → [数据结构](internal/model/model.go) | 通过 `problem_id` 联表，返回题面、样例、资源限制、源码及判题结果，字段放在同一层。 |

[程序入口](cmd/server/main.go) 将数据库、Redis 和消息发布器传给业务层，再把业务层交给 Gin。`api.Service` 定义接口层所需的方法，`service.Repository` 和 `service.Publisher` 分别约定数据库与队列操作。单元测试可以替换这些依赖，独立验证鉴权、重复请求和发布失败等分支。

## 仓库中的配套文件

```text
deploy/
├── docker-compose.infra.yml      OpenGauss、Redis、RabbitMQ、Nacos
└── sql/
    ├── bootstrap_opengauss.sh    首次启动时创建 PG 兼容业务库并导入 SQL
    ├── init_opengauss.sql        三张表、索引、两个演示账号和五道题
    └── zz_grant_permissions.sh   授予业务账号访问表和序列的权限
```

[基础设施配置](../../deploy/docker-compose.infra.yml) 决定脚本挂载位置和执行顺序。[初始化脚本](../../deploy/sql/bootstrap_opengauss.sh) 针对 OpenGauss 5.0.0 处理空字符串兼容问题，保留[原始 SQL](../../deploy/sql/init_opengauss.sql)。跨服务联调以[冻结接口与消息契约](../../docs/03-api-contract.md)为准。
