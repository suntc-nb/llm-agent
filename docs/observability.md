# 可观测性

## 数据流

```text
应用 /metrics ──────────────► Prometheus ◄── node-exporter（宿主机）
                                      ▲
                                      └──── cAdvisor（容器）

应用 OTel SDK ──OTLP HTTP──► Alloy ──gRPC──► Tempo
容器 stdout（Docker json-file）──► Alloy ──HTTP──► Loki

Prometheus / Loki / Tempo ──► Grafana（查询与仪表盘）
Prometheus 评估告警规则 ──► Alertmanager ──SMTP──► Mailpit（本地邮件演练）
```

## 端口约定

| 组件 | 容器内地址 | 宿主机端口 |
|---|---|---|
| Prometheus | `prometheus:9090` | `127.0.0.1:9090` |
| node-exporter | `node-exporter:9100` | 无 |
| cAdvisor | `cadvisor:8080` | 无 |
| Alloy | `alloy:4317`（gRPC）、`alloy:4318`（HTTP）、`alloy:12345`（UI） | `127.0.0.1:12345` |
| Tempo | `tempo:3200`、`tempo:4317` | `127.0.0.1:3200` |
| Loki | `loki:3100` | `127.0.0.1:3100` |
| Grafana | `grafana:3000` | `127.0.0.1:3000` |
| Alertmanager | `alertmanager:9093` | `127.0.0.1:9093` |
| Mailpit | `mailpit:1025`（SMTP）、`mailpit:8025`（UI） | `127.0.0.1:8025` |

所有宿主机端口只绑定回环地址；`/metrics` 在 Nginx 层返回 404，由 Prometheus 在 Compose 网络内直接抓取 `app:8000/metrics`。

## 应用指标

| 指标 | 类型 | 标签 | 含义 |
|---|---|---|---|
| `http_requests_total` | Counter | `method`、`path`、`status` | HTTP 请求总数，`path` 使用路由模板，未匹配为 `unmatched` |
| `http_request_duration_seconds` | Histogram | `method`、`path` | HTTP 耗时，桶覆盖到 300 秒 |
| `chat_streams_total` | Counter | `outcome` | SSE 流结果（`success` / `error`） |
| `llm_stream_duration_seconds` | Histogram | `outcome` | LLM 流式耗时 |
| `llm_first_token_seconds` | Histogram | 无 | 首个 token 延迟（TTFT） |
| `session_memory_cache_total` | Counter | `result` | Redis 会话记忆命中（`hit`）与重建（`miss`） |

此外 Prometheus 还抓取：

- Prometheus 自身指标
- `node-exporter` 的宿主机指标：`node_*`
- `cAdvisor` 的容器指标：`container_*`
- 所有 target 的健康状态：`up`

常用 PromQL：

```promql
up
sum(rate(http_requests_total[$__rate_interval]))
sum by (path, status) (rate(http_requests_total[$__rate_interval]))
histogram_quantile(0.95, sum by (le, path) (rate(http_request_duration_seconds_bucket[$__rate_interval])))
sum(rate(session_memory_cache_total{result="hit"}[$__rate_interval]))
  / clamp_min(sum(rate(session_memory_cache_total[$__rate_interval])), 1e-9)
histogram_quantile(0.95, sum by (le, outcome) (rate(llm_stream_duration_seconds_bucket[$__rate_interval])))
histogram_quantile(0.95, sum by (le) (rate(llm_first_token_seconds_bucket[$__rate_interval])))
sum by (name) (container_memory_working_set_bytes{name!=""})
```

注意：`path` 使用 FastAPI 路由模板（如 `/api/sessions/{session_id}/messages`），不记录真实 `session_id`；`user_id`、`request_id`、`trace_id` 不得作为 Prometheus 标签。

## 链路追踪

应用使用 OpenTelemetry Python SDK，通过 `TelemetrySettings` 读取配置：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `OTEL_SERVICE_NAME` | `llm-agent` | trace 的 `service.name` |
| `OTEL_TRACES_EXPORTER` | `none` | `none` / `console` / `otlp` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | 空 | OTLP HTTP 基础地址，自动补 `/v1/traces` |

- 本地调试可用 `OTEL_TRACES_EXPORTER=console`，span 直接打印到终端，仅用于开发。
- Compose 中应用固定覆盖为：
  - `OTEL_TRACES_EXPORTER=otlp`
  - `OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy:4318`
  - `OTEL_SERVICE_NAME=llm-agent`
- 调用链：应用 OTLP HTTP → Alloy `otelcol.receiver.otlp` → `processor.batch` → `otelcol.exporter.otlp` → Tempo gRPC `4317`。
- 自动埋点覆盖：
  - FastAPI：每个请求生成 SERVER span，`/metrics` 与 `/api/health` 排除；
  - httpx：调用上游 LLM 的 HTTP 请求；
  - SQLAlchemy：每条 SQL 语句（只记录带占位符的 SQL 文本，不记录绑定参数）；
  - Redis：`redis.asyncio` 命令（参数脱敏为 `COMMAND ?`）。
- 采样策略：`ParentBased(root=TraceIdRatioBased(1.0))`，本地全量采样；生产可降低比例。
- otlp 模式使用 `BatchSpanProcessor` 批量异步导出；应用 lifespan 关闭时调用 `provider.shutdown()` 刷出缓冲，避免丢失最后一批 span。
- Tempo 3.x 使用严格 YAML 校验，已移除 2.x 的 `ingester`、`compactor` 配置块；`observability/tempo/tempo.yaml` 使用 3.x 最小单机配置。

常用排查命令：

```bash
curl -s http://127.0.0.1:3200/ready

curl -G -s http://127.0.0.1:3200/api/search \
  --data-urlencode 'tags=service.name=llm-agent' \
  --data-urlencode 'limit=5'

curl -s http://127.0.0.1:3200/api/traces/<traceID>
```

## 日志与关联

- 应用在 Compose 中输出 JSON 到 stdout，关键字段：
  - `timestamp`
  - `level`
  - `request_id`
  - `trace_id`
  - `span_id`
  - `logger`
  - `message`
- Alloy 挂载 `/var/run/docker.sock:ro`，通过 `discovery.docker` 只发现 `com.docker.compose.project=llm-agent` 的容器，再通过 `loki.source.docker` 采集 stdout/stderr。
- Loki 标签只保留低基数字段：`service`（Compose 服务名）与 `container`；`trace_id`、`span_id`、`request_id` 保留在日志正文，不做标签，避免 stream 基数爆炸。
- Loki 存储配置：TSDB + schema v13 + filesystem，保留期 168 小时，compactor 开启 retention。
- Grafana Loki 数据源 derived field：
  - 正则：`"trace_id":\s*"([0-9a-f]{32})"`
  - 链接目标数据源：Tempo（uid `tempo`）
  - 日志中的 `trace_id` 旁显示“查看 Trace”，点击跳转对应调用链。
- Tempo 数据源 `tracesToLogsV2`：
  - `customQuery: true`
  - `filterByTraceID: false`、`filterBySpanID: false`
  - 查询：`{service="app"} |= "$${__trace.traceId}"`
- `/api/health` 与 `/metrics` 被排除追踪，所以它们的日志中 `trace_id` / `span_id` 为 `-`，这是正常现象；登录、会话、聊天等接口的日志才带有效 trace_id。

常用 LogQL：

```logql
{service="app"} |= "/api/auth/login"
{service="app"} | json | level =~ "ERROR|WARNING"
{service="app"} | json | trace_id = "03e5d7e594eee742ee622ff2f9b9f677"
```

常用排查命令：

```bash
curl -s http://127.0.0.1:3100/ready
curl -s http://127.0.0.1:3100/loki/api/v1/labels

START=$(date -u -d '10 minutes ago' +%s)000000000
END=$(date -u +%s)000000000

curl -G -s http://127.0.0.1:3100/loki/api/v1/query_range \
  --data-urlencode 'query={service="app"} |= "/api/auth/login"' \
  --data-urlencode 'limit=5' \
  --data-urlencode "start=$START" \
  --data-urlencode "end=$END"
```

## Grafana

- 数据源由 `observability/grafana/provisioning/datasources/datasources.yaml` 自动配置：
  - Prometheus（uid `prometheus`，默认）
  - Loki（uid `loki`，含 derived field）
  - Tempo（uid `tempo`，含 tracesToLogsV2）
- 仪表盘由 provisioning 自动加载：
  - 文件夹：`LLM Agent`
  - 标题：`LLM Agent Overview`
  - uid：`llm-agent-overview`
  - 面板：HTTP 请求速率、5xx 错误率、HTTP p95 延迟、Redis 缓存命中率、按路径/状态请求速率、按路由 p95 延迟、LLM 流式耗时 p95、首 token 延迟 p95、Redis 命中/未命中速率、容器内存、宿主机 CPU/内存、应用告警/错误日志。
- Grafana 管理员账号来自 `.env`：
  - `GRAFANA_ADMIN_USER`（默认 `admin`）
  - `GRAFANA_ADMIN_PASSWORD`
- 管理员密码只在首次初始化 `grafana_data` 数据卷时写入；之后修改 `.env` 不会自动更新已存在的管理员密码。

访问地址（仅本机回环）：

- Grafana：`http://127.0.0.1:3000`
- Prometheus：`http://127.0.0.1:9090`
- Alloy 调试 UI：`http://127.0.0.1:12345`
- Tempo API：`http://127.0.0.1:3200`
- Loki API：`http://127.0.0.1:3100`

## 告警

### 链路

```text
Prometheus 每 15s 评估规则
  → 条件首次满足进入 pending
  → 持续 for 指定时间后变为 firing
  → 推送 Alertmanager（alertmanager:9093）
  → 按 alertname/severity 分组，等待 group_wait 10s
  → 发送邮件到 Mailpit SMTP（mailpit:1025）
  → Mailpit 收件箱 http://127.0.0.1:8025
```
规则文件：observability/prometheus/rules/alert_rules/alerts.yaml
Alertmanager 配置：observability/alertmanager/alertmanager.yaml

## 保留策略与数据卷

| 组件 | 保留策略 | 数据卷 |
|---|---|---|
| Prometheus | 7 天（`--storage.tsdb.retention.time=7d`） | `prometheus_data` |
| Loki | 168 小时（compactor 开启 retention） | `loki_data` |
| Tempo | 未显式配置，使用 Tempo 默认策略 | `tempo_data` |
| Alloy | 采集位置等状态 | `alloy_data` |
| Grafana | 配置与内置状态 | `grafana_data` |

## 安全注意

- 所有管理端口只绑定 `127.0.0.1`，不开放公网；VM 上通过 SSH 隧道或内网访问。
- Grafana 管理员密码来自 `.env`，`.env` 不提交到仓库。
- 不要把 `trace_id`、`request_id`、`user_id` 等高基数字段作为 Prometheus 或 Loki 标签。
- Alloy 挂载了 `docker.sock`，具备访问 Docker API 的能力，仅适合单机学习环境；生产需使用受限代理或只读日志方案。
- 日志脱敏过滤器仍生效；span 不记录请求头、SQL 绑定参数和 Redis 命令参数。
- Tempo 使用 distroless 镜像，容器内没有 shell/wget，不要给它写容器内 healthcheck，使用宿主机访问 `/ready` 验证。

## 故障演练

目标：验证“指标发现异常 → 日志定位请求 → trace 查看调用细节 → 恢复确认”的完整排障链路。

步骤：

1. 保持整套 Compose 运行，停止 PostgreSQL：
   ```bash
   docker compose stop postgres
   ```
2. 发一个需要查询数据库的登录请求：
   ```bash
   curl -k -i -X POST https://localhost/api/auth/login \
     -H 'Content-Type: application/json' \
     -d '{"username":"no_such_user","password":"wrong-password"}'
   ```
3. 打开 Grafana → `LLM Agent Overview`，观察：
   - `5xx 错误率` 上升（等待 Prometheus 抓取一个周期，约 15 秒）；
   - `应用告警 / 错误日志` 面板出现 `ERROR` 日志；
   - 日志里的 `trace_id` 可通过“查看 Trace”跳转到 Tempo；
   - Tempo span 树中查看失败的数据库查询 span 及错误状态，确认请求卡在 SQL 查询阶段。
4. 恢复 PostgreSQL 并验证：
   ```bash
   docker compose start postgres
   ```
   等待健康检查通过后再发请求，登录接口恢复返回 401（用户名密码错误）而非 500，5xx 指标回落。

预期结论：业务错误率指标反映影响范围，Loki 日志定位具体请求和错误信息，Tempo trace 给出失败发生的调用环节，三者通过同一个 `trace_id` 关联。

## 告警演练
### 1.4 保留策略与数据卷表追加

```markdown
| Alertmanager | 静默与通知状态 | `alertmanager_data` |
