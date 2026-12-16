# `frontend` 源码结构文档（用于课程源码结构报告与截图）

## 目录树

```text
frontend/
├── index.html                       # 单页应用挂载入口
├── package.json                     # Vue 3 + Vue Router + Vite 依赖与脚本
├── vite.config.js                   # Vite 开发代理（/api -> localhost:8080）与打包配置
├── nginx.conf                       # 生产环境静态托管、SPA 路由回退及 SSE 专优反向代理配置
├── Dockerfile                       # node:20-alpine -> nginx:1.25-alpine 多阶段构建
├── src/
│   ├── main.js                      # 应用启动入口，挂载路由与全局样式
│   ├── router.js                    # 路由表（/ 题库列表、/problems/:id 做题详情）
│   ├── style.css                    # 极简无外部 CDN 样式表
│   ├── App.vue                      # 顶栏导航、登录会话保持与全局登录弹窗容器
│   ├── api/
│   │   └── client.js                # 统一信封请求封装、Idempotency-Key 生成、SSE ReadableStream 增量解析器
│   ├── components/
│   │   ├── AuthModal.vue            # 登录/注册弹窗（含 student1 / admin 快捷填充按钮）
│   │   └── AiDiagnoseDrawer.vue     # AI Debug Agent 流式诊断侧边栏（工具卡片 + token 流 + 熔断/降级提示）
│   └── views/
│       ├── ProblemListView.vue      # 页面 1：算法题库列表页
│       └── ProblemDetailView.vue    # 页面 2：题面展示、提交代码、1 秒状态轮询与失败用例卡片
└── SOURCE_STRUCTURE.md              # 本源码结构说明文档
```

## 核心设计要点

- **无外部 CDN 依赖**：全部 UI 样式与组件本地打包，保障在断网的 VMware 虚拟机中秒开。
- **SSE 增量解析与容错**：`client.js` 中的 `diagnoseStream()` 在解析流之前先判断 `!resp.ok` 与 `Content-Type`，遇到网关熔断返回的 `50301` JSON 直接呈现降级提示卡片；正常流内按 `\n\n` 逐块解析 `tool_call`、`tool_result`、`token`、`error`（`50302`）与 `done`。
- **Nginx 流式代理**：`nginx.conf` 中针对 `location = /api/v1/ai/diagnose` 重复配置 `proxy_pass http://gateway-auth:8080;` 并显式关闭 `proxy_buffering` 与 `gzip`。
