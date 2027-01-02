# LLM Agent Chat

[![CI](https://github.com/suntc-nb/llm-agent/actions/workflows/ci.yaml/badge.svg)](https://github.com/suntc-nb/llm-agent/actions/workflows/ci.yaml)

基于 FastAPI 的多会话大模型对话应用，实现用户鉴权、会话持久化、SSE 流式响应与基于 token 预算的上下文管理。

后端以分层结构组织（core / models / schemas / server / utils），前端为无框架的原生 JS，整体不依赖任何前端构建工具。

## 功能特性

- **用户鉴权**：注册 / 登录，JWT 令牌 + Argon2 密码哈希
- **多会话管理**：会话创建、列表、删除，历史消息按时间序拉取，消息级联删除
- **流式对话**：SSE 逐块推送，前端边接收边渲染
- **上下文管理**：按 token 数而非消息条数裁剪历史，超出预算时丢弃最早的对话
- **会话记忆**：Redis 承载热会话并设置 TTL，未命中时从 PostgreSQL 历史重建
- **结构化日志**：contextvars 贯穿 `request_id`，支持 `text` / `json` 两种输出格式
- **离线 Swagger**：UI 资源本地化，不依赖 CDN，内网环境可用
- **可观测性**：Prometheus 指标、Loki 日志、Tempo trace 与 Grafana 仪表盘，`trace_id` 贯穿日志与调用链
- **告警**：Prometheus 规则评估 + Alertmanager 分组路由 + Mailpit 本地邮件演练

## 技术栈

| 层 | 选型 |
|---|---|
| Web 框架 | FastAPI + Uvicorn |
| 反向代理 | Nginx（自签 TLS、SSE 代理） |
| ORM / 迁移 | SQLAlchemy 2.x + Alembic |
| 数据库 | PostgreSQL 16 + asyncpg |
| 缓存 | Redis 7（redis.asyncio） |
| 配置 | pydantic-settings + `.env` |
| HTTP 客户端 | httpx（异步、流式） |
| 鉴权 | PyJWT + pwdlib(Argon2) |
| 分词 | 启发式 TokenCounter（不依赖模型分词器） |
| 前端 | 原生 HTML / CSS / JavaScript |
| 可观测性 | OpenTelemetry + Prometheus + Loki + Tempo + Alloy + Grafana + Alertmanager |

## 目录结构

```
src/llm_app/
├── core/          配置、数据库连接、Redis 客户端、日志、请求上下文
├── models/        SQLAlchemy ORM 模型
├── schemas/       Pydantic 请求/响应模型
├── server/        应用入口、鉴权、依赖注入
├── utils/         LLM 客户端封装、滑动窗口内存、会话记忆存储
└── static/        前端页面、样式、脚本、本地 Swagger 资源
alembic/           数据库迁移脚本
compose.yaml       Docker Compose 编排
Dockerfile         应用镜像构建
nginx/             Nginx 配置与证书挂载目录
scripts/           本地开发脚本（含证书生成、Redis 启动）
observability/     Prometheus、Loki、Tempo、Alloy、Grafana 配置
.github/workflows/ GitHub Actions CI

```

## 快速开始

### 方式一：Docker Compose（推荐）

前置条件：Docker Desktop 已启动。

```bash
# 1. 准备环境变量
cp .env.example .env
# 填写 POSTGRES_PASSWORD、REDIS_PASSWORD、SECRET_KEY、BIGMODEL_* 、GRAFANA_ADMIN_PASSWORD等字段

# 2. 生成本地自签证书
bash scripts/gen_self_signed_cert.sh

# 3. 构建并启动全部服务
docker compose up -d --build

# 4. 确认服务状态
docker compose ps -a
```

启动后访问（自签证书会有浏览器警告，选择继续访问）：

- 对话界面：`https://localhost/static/index.html`
- 接口文档：`https://localhost/docs`
- Grafana：`http://127.0.0.1:3000`（需先登录，账号来自 `.env`）
- Prometheus：`http://127.0.0.1:9090`
- Alertmanager：`http://127.0.0.1:9093`
- Mailpit 收件箱：`http://127.0.0.1:8025`

停止并保留数据：

```bash
docker compose down
```

### 方式二：本地进程（开发调试）

```bash
# 1. 启动 PostgreSQL 与 Redis（命令见 docs/dev-setup.md）
bash scripts/start-redis.sh

# 2. 安装依赖
uv sync

# 3. 准备环境变量，DATABASE_URL / REDIS_URL 指向 localhost
cp .env.example .env

# 4. 初始化数据库
uv run alembic upgrade head

# 5. 启动服务
uv run uvicorn llm_app.server.app:app --reload
```

本地进程模式访问：

- 对话界面：`http://127.0.0.1:8000/static/index.html`
- 接口文档：`http://127.0.0.1:8000/docs`

## 测试与检查

```bash
uv run pytest -q
uv run pytest --cov=src/llm_app --cov-report=term-missing
uv run ruff check src tests
uv run pyright
```

当前包含 95 个单元测试，覆盖率门槛为 80%，提交前由 pre-commit 自动执行 lint、格式化与密钥扫描。

## 持续集成

工作流定义在 [.github/workflows/ci.yaml](.github/workflows/ci.yaml)，在 push 到 `main`、指向 `main` 的 Pull Request 以及手动触发时运行。

| Job | 内容 |
|---|---|
| `Lint, type check and tests` | `ruff check`、`ruff format --check`、`pyright`、`pytest --cov` |
| `Build Docker image` | 质量检查通过后构建 Docker 镜像，验证 Dockerfile |

CI 使用占位环境变量，不依赖本地 `.env`，也不包含任何真实密钥。建议在 GitHub 仓库 Settings → Branches 为 `main` 添加保护规则，把上述两个 job 设为合并前必须通过的检查。

## 环境变量

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 异步连接串 |
| `REDIS_URL` | Redis 连接串 |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Compose 中 PostgreSQL 初始化与连接串拼接 |
| `REDIS_PASSWORD` | Compose 中 Redis 口令与连接串拼接 |
| `BIGMODEL_API_KEY` | 大模型 API 密钥 |
| `BIGMODEL_ZAI_URL` | 模型服务地址（OpenAI 兼容接口） |
| `BIGMODEL_MODEL_NAME` | 模型名称 |
| `SECRET_KEY` | JWT 签名密钥 |
| `ALGORITHM` | JWT 签名算法 |
| `TOKEN_EXPIRE_TIME` | 令牌有效期（分钟） |
| `LOG_LEVEL` / `LOG_FORMAT` | 日志级别与格式（`text` / `json`） |
| `OTEL_SERVICE_NAME`、`OTEL_TRACES_EXPORTER`、`OTEL_EXPORTER_OTLP_ENDPOINT`|OTEL模式配置和站点
|`GRAFANA_ADMIN_USER`、`GRAFANA_ADMIN_PASSWORD`|Grafana的用户名和密码

## 关键实现说明

**1. 共享 HTTP 客户端由 lifespan 管理**

`httpx.AsyncClient` 的连接池与异步原语绑定在创建它的事件循环上，因此不能在模块顶层创建。应用在 lifespan 中创建、在关闭时释放，并通过依赖注入提供给路由。超时按用途拆分：建连 10 秒失败即放弃，流式读取放宽到 120 秒。

**2. 流式链路关闭压缩协商**

SSE 场景下带 `Content-Encoding` 的响应会被中间层缓冲，导致增量内容迟迟不吐出。请求头显式携带 `Accept-Encoding: identity` 规避。

**3. 上下文按 token 预算裁剪**

直接按消息条数截断会让长消息挤爆模型上下文，按字符数又不准。这里用启发式 TokenCounter 估算：中日韩字符约 1 token/字，其他字符约 4 字符/token，再乘安全系数，超出预算时从最早的对话开始丢弃。

**4. 会话记忆的 Redis 缓存与双重检查重建**

会话热数据保存在 Redis，key 为 `session:{session_id}:messages`，TTL 默认 2 小时。读取顺序是 Redis → PostgreSQL；未命中时获取会话级 Redis 分布式锁，在锁内二次检查后从数据库重建历史并写回 Redis。assistant 消息落库成功后刷新 Redis；Redis 写入失败只记录日志，不中断 SSE 流。

**5. 请求 ID 贯穿日志**

中间件为每个请求生成或读取 `X-Request-ID` 写入 contextvars，日志格式化器从中取值，一次请求的所有日志行可被串联检索。

**6. 容器编排与一次性迁移**

`compose.yaml` 编排 `postgres`、`redis`、`migrate`、`app` 四个服务。`migrate` 是一次性容器，执行 `alembic upgrade head` 后退出；`app` 通过 `service_completed_successfully` 等待迁移完成，并依赖 PostgreSQL/Redis 的健康检查。容器内日志设为 JSON 输出到 stdout，由 Docker 日志驱动收集，不写容器内文件。

**7. Nginx 反向代理与 SSE**

Nginx 监听 80/443，80 统一 301 跳转 HTTPS，自签证书由 `scripts/gen_self_signed_cert.sh` 生成且不提交仓库。所有请求转发到容器网络内的 `app:8000`，`/api/chat/stream` 关闭 `proxy_buffering` 和 `gzip` 并把读写超时放宽到 300 秒，保证 SSE 逐块下发。应用容器只在 Compose 网络内暴露 8000，不向宿主机发布端口。

**8. 可观测性链路**

Prometheus 拉取应用 `/metrics`、node_exporter 和 cAdvisor；应用通过 OpenTelemetry SDK 把 trace 经 OTLP HTTP 发往 Alloy，再由 Alloy 转发 Tempo；容器日志由 Alloy 通过 Docker socket 采集进 Loki。应用 JSON 日志携带 `trace_id` / `span_id`，Grafana 的 Loki 数据源用 derived field 提取 `trace_id` 跳转 Tempo，Tempo 通过 `tracesToLogsV2` 反向查日志。所有可观测性 UI 只绑定 `127.0.0.1`。

**9. 告警链路**

Prometheus 按 `observability/prometheus/rules/alert_rules/alerts.yaml` 评估告警，满足 `for` 持续时间后推送给 Alertmanager；Alertmanager 按 `alertname`、`severity` 分组并路由，`send_resolved: true` 在恢复后发送恢复通知。本地用 Mailpit 接收邮件，生产环境替换为真实 SMTP 或 Webhook。

## 文档

- [系统架构](docs/architecture.md)
- [架构决策记录](docs/adr/README.md)
- [错误码目录](docs/error-codes.md)
- [环境变量](docs/environment.md)
- [本地开发环境](docs/dev-setup.md)
- [可观测性](docs/observability.md)
- [备份与恢复策略](docs/backup-and-restore.md)
- [运行手册](docs/runbook.md)

## 路线图

| 阶段 | 内容 |
|---|---|
| Phase 0 | 文档、依赖治理、工程基线 |
| Phase 1 | PostgreSQL + asyncpg |
| Phase 2 | 启发式 TokenCounter，移除 torch / transformers |
| Phase 3 | Redis 会话记忆 |
| Phase 4 | Docker Compose |
| Phase 5 | Nginx、自签 TLS、SSE 代理配置 |
| Phase 6 | GitHub Actions CI |
| Phase 7 | Prometheus + Loki + Tempo + Grafana + Alloy + Alertmanager |
| Phase 8 | VM 部署与 SSH 自动发布 |
| Phase 9 | 备份、回滚与运行手册 |
| Phase 10 | 集成测试、压测与文档收尾 |

## 已知限制

- **RAG 与 Agent 尚未集成**：当前只完成对话与流式链路。
- **Redis 故障未做运行时降级**：启动时会 `ping`，运行期间 Redis 不可用会导致相关请求失败。
- **前端未做工程化**：原生 JS，无构建流程与组件拆分。
- **测试以单元测试为主**：集成测试与端到端测试尚未覆盖。
- **告警通知渠道仅本地演练**：当前通过 Mailpit 接收告警邮件，生产环境需要接入真实邮箱或 Webhook，并按真实流量校准阈值。
- **本地存储无高可用**：备份与恢复、发布回滚和故障处理已写入文档（[备份与恢复策略](docs/backup-and-restore.md)、[运行手册](docs/runbook.md)），但定时自动备份、异地存储和自动回滚尚未在 VM 上落地。
- **单实例部署**：当前运行单个 app 实例，Nginx 与自签 TLS 已接入；多实例与自动扩缩容留待后续。
