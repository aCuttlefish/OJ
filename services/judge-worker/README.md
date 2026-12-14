# Elastic Judge Worker Service (`services/judge-worker`)

- **负责人**：刘罡甫（分支 `feat/judge-lgf`）
- **技术栈**：Python 3.11 + FastAPI + RabbitMQ Consumer + 受限沙箱（Python / C++）+ Nacos（内部端口 `8083`，禁止映射宿主机端口）
- **必读规范**：
  1. [../../AGENTS.md](../../AGENTS.md)
  2. [../../docs/03-api-contract.md](../../docs/03-api-contract.md)
  3. [../../docs/tasks/task-4-liugangfu-judge-deploy.md](../../docs/tasks/task-4-liugangfu-judge-deploy.md)

请让你的 AI Harness 读取上述文档后，在本目录完成服务源码、`pytest` 测试、`Dockerfile`、`SOURCE_STRUCTURE.md` 和 `DEFENSE_QA.md`。
