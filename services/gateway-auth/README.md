# Gateway & Auth Service (`services/gateway-auth`)

- **负责人**：陈宏伟（分支 `feat/gateway-chw`）
- **技术栈**：Go 1.22 + Gin + `gobreaker` + Nacos v2 + OpenGauss + Redis（容器内监听 `SERVICE_PORT=8080`）

## 本地运行与测试

```bash
# 运行全部单元测试（使用内存 Mock 依赖，无需先起容器）
go test -v ./...

# 若本机未装 Go，可通过 Docker 官方镜像运行测试
docker run --rm -v "${PWD}:/app" -w /app -e GOPROXY=https://goproxy.cn,direct golang:1.22-alpine go test -v ./...

# 构建镜像
docker build -t oj-gateway-auth:test .
```

## 相关文档

- [内部源码结构说明](SOURCE_STRUCTURE.md)
- [现场答辩技术问答](DEFENSE_QA.md)
- [全局接口契约](../../docs/03-api-contract.md)
