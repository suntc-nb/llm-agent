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
    PR[Prometheus] -. scrape .-> A1
    PR -. scrape .-> A2
    PR -. scrape .-> NE[node_exporter]
    PR -. scrape .-> CA[cAdvisor]
    T --> G[Grafana]
    K --> G
    PR --> G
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

| 服务 | 作用 | 依赖与健康检查 |
|---|---|---|
| `postgres` | PostgreSQL 16 数据存储 | `pg_isready` |
| `redis` | Redis 7 会话记忆 | `redis-cli ping` |
| `migrate` | 一次性执行 `alembic upgrade head` | 等待 `postgres` 健康 |
| `app` | FastAPI 应用，仅在内部网络暴露 8000 | 等待 `postgres`、`redis` 健康且 `migrate` 成功退出 |
| `nginx` | TLS 终止与反向代理，80 跳转 443 | 等待 `app` 健康 |

## 三类遥测

| 信号 | 产生方 | 采集方 | 存储 | 查询 |
|---|---|---|---|---|
| Metrics | 应用、node_exporter、cAdvisor | Prometheus | Prometheus | Grafana |
| Logs | 应用 JSON 日志 | Alloy | Loki | Grafana |
| Traces | OpenTelemetry SDK | Alloy | Tempo | Grafana |

## 当前进度

| 能力 | 状态 |
|---|---|
| 数据库 | PostgreSQL + asyncpg（已完成） |
| 会话记忆 | Redis（已完成） |
| 部署 | Nginx（自签 TLS）+ Docker Compose（已完成） |
| CI/CD | CI（GitHub Actions：lint/type/test/docker build）已完成；SSH 自动部署待 Phase 8 |
| 可观测性 | 仅日志，目标 Metrics + Logs + Traces |

相关决策见 [docs/adr/](adr/README.md)。
