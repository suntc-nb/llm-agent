# 架构决策记录（ADR）

记录项目中不可轻易逆转的技术决策。每篇 ADR 说明背景、决策、后果和备选方案。

| 编号 | 主题 | 状态 |
|---|---|---|
| [0001](0001-postgres-asyncpg.md) | PostgreSQL + asyncpg，移除 SQLite | Accepted |
| [0002](0002-redis-session-memory.md) | Redis 外置会话记忆 | Accepted |
| [0003](0003-heuristic-token-counter.md) | 启发式 TokenCounter | Accepted |
| [0004](0004-observability-stack.md) | Prometheus + Loki + Tempo + Grafana + Alloy | Accepted |
| [0005](0005-single-vm-compose-deploy.md) | 单机 VM + Docker Compose 部署 | Accepted |
| [0006](0006-alerting.md) | 告警：Prometheus 规则 + Alertmanager + Mailpit 本地邮件 | Accepted |
