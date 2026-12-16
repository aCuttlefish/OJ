# Frontend (`frontend`)

- **负责人**：陈宏伟（分支 `feat/gateway-chw`）
- **技术栈**：Vue 3 + Vite + Nginx

## 本地开发与构建

```bash
npm install
npm run build

# 构建容器镜像
docker build -t oj-frontend:test .
```

## 相关文档

- [内部源码结构说明](SOURCE_STRUCTURE.md)
- [全局接口契约](../docs/03-api-contract.md)
- [网关后端说明](../services/gateway-auth/README.md)
