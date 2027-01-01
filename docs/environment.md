# 环境变量

## 当前生效

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | 空 | PostgreSQL 异步连接串，格式 `postgresql+asyncpg://user:pass@host:5432/db` |
| `BIGMODEL_API_KEY` | 空 | 大模型 API 密钥 |
| `BIGMODEL_ZAI_URL` | 空 | OpenAI 兼容接口地址 |
| `BIGMODEL_MODEL_NAME` | 空 | 模型名称 |
| `SECRET_KEY` | 空 | JWT 签名密钥，生产环境必须使用强随机值 |
| `ALGORITHM` | `HS256` | JWT 签名算法 |
| `TOKEN_EXPIRE_TIME` | `30` | 令牌有效期（分钟） |
| `LOG_LEVEL` | `INFO` | 日志级别 |
| `LOG_FORMAT` | `text` | `text` 或 `json` |
| `LOG_FILE` | 空 | 日志文件路径，空表示只输出控制台 |
| `LOG_MAX_BYTES` | `10485760` | 单个日志文件最大字节数 |
| `LOG_BACKUP_COUNT` | `5` | 轮转保留文件数 |
| `LOG_REDACT` | `true` | 是否启用敏感信息脱敏 |
| `REDIS_URL` | 空 | Redis 连接串，格式 `redis://:<password>@localhost:6379/0` |
| `POSTGRES_USER` | `llm` | Compose 中 PostgreSQL 用户 |
| `POSTGRES_PASSWORD` | 空 | Compose 中 PostgreSQL 密码 |
| `POSTGRES_DB` | `llm_agent` | Compose 中数据库名 |
| `REDIS_PASSWORD` | 空 | Compose 中 Redis 口令 |
| `OTEL_SERVICE_NAME` | `llm-agent` | 服务名，写入 trace 的 resource 属性 |
| `OTEL_TRACES_EXPORTER` | `none` | `none` / `console` / `otlp`；Compose 中固定为 `otlp` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | 空 | OTLP HTTP 基础地址；Compose 中为 `http://alloy:4318` |
| `GRAFANA_ADMIN_USER` | `admin` | Grafana 管理员用户名 |
| `GRAFANA_ADMIN_PASSWORD` | 空 | Grafana 管理员密码，本地 `.env` 必填 |


`DATABASE_URL` / `REDIS_URL` 用于本地直接运行应用；Docker Compose 会用 `POSTGRES_*`、`REDIS_PASSWORD` 生成指向 `postgres` / `redis` 的连接串，并把应用的 OTEL 导出固定覆盖为 `otlp` + `http://alloy:4318`。`GRAFANA_ADMIN_PASSWORD` 只在首次初始化 Grafana 数据卷时写入。

## 后续阶段引入

| 变量 | 阶段 | 说明 |
|---|---|---|
| `ENV` | Phase 8 | `development` / `production` |

具体变量名在对应阶段落地时以 `.env.example` 为准。

## 文件约定

| 文件 | 用途 | 是否提交 |
|---|---|---|
| `.env.example` | 变量模板，敏感字段留空 | 是 |
| `.env` | 本地开发配置 | 否 |
| `.env.production` | VM 生产配置 | 否 |
| `nginx/certs/` | 本地自签证书与私钥 | 否 |

## 安全规则

- `SECRET_KEY`、`BIGMODEL_API_KEY` 不得写入仓库、镜像和日志。
- 生产环境变量通过 VM 上的 `.env.production` 注入。
- 怀疑密钥泄露时立即轮换，并让现有 Token 失效。
- 日志中的密码、Token、手机号、身份证号会经过脱敏过滤器。
