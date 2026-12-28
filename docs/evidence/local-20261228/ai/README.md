# 判题与 AI 诊断的本地测试记录

**项目版本**　[aCuttlefish/OJ · 7f7b8b7](https://github.com/aCuttlefish/OJ/tree/7f7b8b7dfc826d25de26e27e2f0975a86629936c)。核对该提交中两个服务的 62 个受版本控制文件，测试使用原服务代码。以下结果来自本地 Linux 环境，不能直接代表华为云的网络延迟和生产吞吐量。

## 一　Python 测试

| 服务 | 运行结果 | 关键验证点 |
| --- | --- | --- |
| ai-agent | 61 通过 | 归属校验、工具调用、模型异常、动态配置、缓存及 SSE。使用测试替身。 |
| judge-worker | 94 通过，1 条警告 | 包含 24 个沙箱测试，实际执行 Python 和编译 C++ 样例。并发信号量测试使用模拟耗时。 |

警告来自 FastAPI 测试客户端沿用 Starlette 即将弃用的 HTTPX 调用方式。记录见 [套件输出](recorded/suites.log)、[诊断逐例结果](recorded/ai-agent-cases.log) 和 [判题逐例结果](recorded/judge-worker-cases.log)。两种输出由独立运行生成，耗时可能不同。通过数只统计这两个 Python 服务，不包含 Go 服务或线上联调。

## 二　诊断服务故障注入（S6）

在回环地址上启动原 FastAPI 应用和 Uvicorn，以 HTTP 请求诊断编号 1001 的 TLE 提交。模型客户端使用项目中的 OpenAI SDK，关闭 SDK 重试。将上游地址设为本地 HTTP 测试服务器，分别返回 401、429 或一直静默至客户端超时。没有调用商业模型。题库详情和判题客户端使用仓库中的测试替身，缓存使用 `MemoryCache`。本实验未经过 API 网关、真实 Redis 或真实消息队列。

缩短超时至 500 ms 后，对 JSON、SSE 各做一次 429 预热，随后每种故障、每种格式各请求 10 次。另起一个服务实例，在默认 25 秒客户端超时配置下预热 SSE，再单测 1 次静默故障。预热排除在下表之外。用 `perf_counter_ns` 从客户端发起本地 POST 前开始计时。首帧以读完首个完整 SSE 帧为准，结束以读完整份响应体为准。单位为毫秒。

| 上游故障 | 响应 | 样本数 | 客户端超时 | 首帧中位数 | 总耗时中位数 | 总耗时最大值 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 401 | JSON | 10 | 500 | — | 48.03 | 55.98 |
| 401 | SSE | 10 | 500 | 43.49 | 43.98 | 47.79 |
| 429 | JSON | 10 | 500 | — | 51.89 | 175.89 |
| 429 | SSE | 10 | 500 | 43.55 | 43.95 | 51.90 |
| 无响应 | JSON | 10 | 500 | — | 555.02 | 657.83 |
| 无响应 | SSE | 10 | 500 | 522.79 | 523.81 | 704.60 |
| 无响应 | SSE | 1 | 25,000 | 25,012.25 | 25,013.64 | 25,013.64 |

61 次计入统计的降级请求均返回 HTTP 200、业务码 50302，响应中提供规则生成的 TLE 分析，未写入缓存，也没有发起判题试跑。SSE 先输出规则文本，以 `error` 结束。默认超时单例显示用户可能等待约 25 秒才收到首帧。该单例只表明本次等待时间，多轮模型调用还会累积其他耗时。AI 容器断开引起的网关 50301 需通过另一项实验验证。

原始数据包括[逐次测量](recorded/measurements.csv)、[终端输出](recorded/faults.log)与[一次上游 401 对应的实际 SSE](recorded/example.sse)。

## 三　同键并发、提问变化与提交权限（S5、S7）

用独立的单进程服务实例和空缓存发起 10 个并发诊断，均为同一个用户、同一个终态提交、相同问题且无历史。模型替身等待 150 ms 后返回固定文本，检查模型请求次数和服务端缓存标记。这组结果只说明受控输入下的行为。

| 操作 | 实际观察 |
| --- | --- |
| 10 次同键请求 | 读取提交详情 10 次，模型替身仅收到 1 次调用，9 次响应带复用标记，新增 1 条缓存。 |
| 已有缓存时改用其他学生身份 | HTTP 403、业务码 40301，未开启 SSE，缓存命中、模型调用和试跑均未增加。 |
| 原用户更改问题 | 未命中缓存，新增 1 次模型替身调用。 |

[复用与权限检查结果](recorded/reuse.json)记录断言所用的原始计数。该实验不能估计学生群体的实际缓存命中率，也不能证明多副本能跨进程合并请求。

## 四　复现

运行环境采用 Linux、Python 3.12.16、g++ 14.2.0 和 util-linux 2.41.5 的 `prlimit`。项目 Dockerfile 使用 Python 3.11，本轮直接在本地 Python 环境执行。以下命令使用独立环境，测试时清除外部环境变量。指向所需源码版本，将第一行中的路径替换为仓库绝对路径，从本目录执行。

```bash
export OJ_ROOT=/path/to/OJ
export OJ_VENV="$PWD/.venv"
python3 -m venv "$OJ_VENV"
"$OJ_VENV/bin/python" -m pip install -c test-versions.txt \
  -r "$OJ_ROOT/services/ai-agent/requirements-dev.txt" \
  -r "$OJ_ROOT/services/judge-worker/requirements-dev.txt"
bash replay.sh all
bash replay.sh full
```

`full` 包含默认 25 秒静默样本。快速演示可用 `bash replay.sh probe`，此时每组只采 3 次，并省略默认超时单例。每次重跑结果保存到单独的 `retest-*` 目录，不覆盖已有实验记录。`test-versions.txt` 为本次主要测试依赖的版本约束。若要再生成两份逐例结果，在各自服务根目录使用同一环境运行以下命令。

```bash
"$OJ_VENV/bin/python" -m pytest -v --no-header --disable-warnings -p no:cacheprovider --color=no tests
```
