# 系统架构

## 目标形态

单机 Docker Compose 部署，Nginx 统一入口，应用无状态化，会话外置到 Redis，数据落 PostgreSQL，遥测数据由 Alloy 统一采集。

```mermaid
flowchart LR
    B[Browser] -->|HTTPS 自签证书| N[Nginx]
    N -->|HTTP / SSE| A1[FastAPI 实例 1]
    N -->|HTTP / SSE| A2[FastAPI 实例 2]
    A1 --> P[(PostgreSQL)]
    A2 --> P
    A1 --> R[(Redis)]
    A2 --> R
    A1 -->|HTTPS| L[LLM 上游]
    A2 -->|HTTPS| L

    A1 -. OTLP .-> AL[Alloy]
    A2 -. OTLP .-> AL
    AL -. traces .-> T[Tempo]
    AL -. logs .-> K[Loki]
    D[Docker 容器 stdout] --> AL
    PR[Prometheus] -. scrape .-> A1
    PR -. scrape .-> A2
    PR -. scrape .-> NE[node_exporter]
    PR -. scrape .-> CA[cAdvisor]
    T --> G[Grafana]
    K --> G
    PR --> G
    PR --> AM[Alertmanager]
    AM -->|SMTP| MP[Mailpit]
```

## 请求链路

1. 浏览器通过 HTTPS 访问 Nginx。
2. Nginx 终止 TLS，把请求转发给 FastAPI。
3. `RequestContextMiddleware` 生成或校验 `X-Request-ID`，写入日志上下文。
4. 认证依赖解析 JWT，得到 `user_id`。
5. 会话消息优先从 Redis 读取；未命中时从 PostgreSQL 重建并写回 Redis。
6. 调用上游 LLM，SSE 流式返回；Nginx 对该路径关闭缓冲。
7. 响应头回传 `X-Request-ID`，异常统一转换为错误响应。
8. 请求结束后写入访问日志、指标和 trace。

## 容器编排

| 服务 | 作用 | 端口与访问 |
|---|---|---|
| `postgres` | PostgreSQL 16 数据存储 | `127.0.0.1:5432` |
| `redis` | Redis 7 会话记忆 | `127.0.0.1:6379` |
| `migrate` | 一次性执行 `alembic upgrade head` | 无 |
| `app` | FastAPI 应用 | 仅内部网络 `app:8000`（`/metrics` 不经过 Nginx） |
| `nginx` | TLS 终止与反向代理，80 跳转 443 | `80` / `443` |
| `prometheus` | 抓取并存储指标 | `127.0.0.1:9090` |
| `node-exporter` | 宿主机 CPU / 内存 / 磁盘指标 | 内部 `node-exporter:9100` |
| `cadvisor` | 容器 CPU / 内存指标 | 内部 `cadvisor:8080` |
| `alloy` | OTLP 接收转发、Docker 日志采集 | 内部 `alloy:4317` / `4318`，UI `127.0.0.1:12345` |
| `tempo` | trace 存储与查询 | `127.0.0.1:3200` |
| `loki` | 日志存储与查询 | `127.0.0.1:3100` |
| `grafana` | 统一可视化与数据源 | `127.0.0.1:3000` |
| `alertmanager` | 告警分组、路由、去重与静默 | `127.0.0.1:9093` |
| `mailpit` | 本地 SMTP 测试邮箱（告警通知演练） | `127.0.0.1:8025`，内部 SMTP 1025 |

## 三类遥测

| 信号 | 产生方 | 采集方 | 存储 | 查询 |
|---|---|---|---|---|
| Metrics | 应用 `/metrics`、node_exporter、cAdvisor | Prometheus（拉取） | Prometheus | Grafana |
| Logs | 容器 stdout（应用 JSON 日志） | Alloy（Docker socket） | Loki | Grafana |
| Traces | OpenTelemetry SDK（OTLP HTTP） | Alloy | Tempo | Grafana |
告警由 Prometheus 评估 `observability/prometheus/rules/alert_rules/alerts.yaml`，发送给 Alertmanager，再由 Mailpit 模拟邮件接收。

## 当前进度

| 能力 | 状态 |
|---|---|
| 数据库 | PostgreSQL + asyncpg（已完成） |
| 会话记忆 | Redis（已完成） |
| 部署 | Nginx（自签 TLS）+ Docker Compose（已完成） |
| CI/CD | CI（GitHub Actions：lint/type/test/docker build）已完成；SSH 自动部署待 Phase 8 |
| 可观测性 | Prometheus + Loki + Tempo + Grafana + Alloy + Alertmanager + node_exporter + cAdvisor（已完成） |
| 运维文档 | 备份与恢复策略、发布/回滚与故障运行手册已文档化；自动化备份与 VM 实施待 VM 就绪 |

相关决策见 [docs/adr/](adr/README.md)。
