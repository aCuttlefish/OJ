# Frontend (`frontend`)

基于 **Vue 3 + Vue Router + Vite + Nginx** 构建的在线评测前端工程，静态资源本地打包，无外部 CDN 依赖。

## 目录结构

```text
frontend/
├── index.html                        # 单页应用入口
├── package.json / package-lock.json  # 前端依赖与构建脚本
├── vite.config.js                    # 开发代理（/api -> localhost:8080）与打包配置
├── nginx.conf                        # 静态托管、SPA 回退、动态 DNS 解析与无缓冲 SSE 代理
├── Dockerfile                        # node:20-alpine -> nginx:1.25-alpine 多阶段构建
├── public/data/                      # 内置 Hot 100 题库、清单与题解静态数据
└── src/
    ├── main.js                       # 应用挂载入口
    ├── router.js                     # 前端路由配置
    ├── style.css                     # 全局样式
    ├── App.vue                       # 顶栏导航、会话保持与认证弹窗
    ├── api/client.js                 # 统一响应信封请求封装、幂等键生成与 SSE 流解析
    ├── components/
    │   ├── AiDiagnoseDrawer.vue      # AI Debug Agent 流式诊断抽屉（fix/hint + 多轮追问）
    │   ├── AuthModal.vue             # 登录/注册弹窗
    │   ├── BatchImportModal.vue      # 管理员批量导入题目弹窗
    │   ├── CodeEditor.vue            # 代码编辑器组件
    │   ├── CreateProblemModal.vue    # 管理员新增/编辑题目弹窗
    │   └── SubmissionDetailModal.vue # 提交详情与失败用例弹窗
    ├── utils/
    │   ├── builtinProblemPack.js     # 内置题包工具
    │   ├── editorials.js             # 题解加载工具
    │   ├── hot100Store.js            # Hot 100 状态管理
    │   ├── markdown.js               # Markdown 渲染封装
    │   ├── testdataParser.js         # 测试用例解析工具
    │   └── todoStore.js              # 刷题清单本地状态
    └── views/
        ├── ProblemListView.vue       # 题库列表（分页、难度筛选、搜索）
        ├── ProblemDetailView.vue     # 题面展示、代码提交与 1s 状态轮询
        ├── ProblemListsView.vue      # 题单视图（Hot 100 / 待办）
        └── SubmissionsView.vue       # 提交记录列表视图
```

## 实现要点

- **SSE 增量解析与错误降级**：`src/api/client.js` 在读取流之前先检查 HTTP 状态码与 `Content-Type`，遇到网关熔断返回的 `50301` JSON 直接呈现错误提示；流式响应按 `\n\n` 增量解析 `tool_call`、`tool_result`、`token`、`error`（`50302`）与 `done`。
- **Nginx 动态解析与流式代理**：`nginx.conf` 配置 `resolver 127.0.0.11 valid=5s ipv6=off;` 并通过变量 `proxy_pass $gateway_upstream`，防止网关容器重建换 IP 后出现 `502 Bad Gateway`；同时对 `/api/v1/ai/diagnose` 显式关闭 `proxy_buffering` 与 `gzip`。

## 本地开发与构建

```bash
npm install
npm run dev       # 本地开发（默认代理 /api 至 http://localhost:8080）
npm run build     # 生产构建输出至 dist/

# 构建容器镜像
docker build -t oj-frontend:test .
```

## 相关文档

- [接口与消息契约](../docs/03-api-contract.md)
- [网关服务说明](../services/gateway-auth/README.md)
