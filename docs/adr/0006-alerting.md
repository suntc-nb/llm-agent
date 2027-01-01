# ADR-0006: 告警方案

## 状态

Accepted（Phase 7E 落地）

## 背景

指标、日志、trace 和仪表盘只能支持事后排查，不能主动发现故障。需要规则评估、告警分组去重、恢复通知和可替换的通知渠道。

## 决策

- Prometheus 评估 `observability/prometheus/rules/alert_rules/alerts.yaml` 中的规则，使用 `for` 避免瞬时抖动。
- 告警推送 Alertmanager（`alertmanager:9093`），按 `alertname`、`severity` 分组，配置 `group_wait`、`group_interval`、`repeat_interval` 和 `send_resolved`。
- 本地学习环境用 Mailpit 模拟 SMTP 邮件接收；生产替换为真实 SMTP 或 Webhook，凭证仅通过 `.env` 或密钥管理注入。
- 首批规则覆盖目标存活、HTTP 5xx 比例、非 SSE p95 延迟、LLM 流式错误率、宿主机内存；阈值作为初始基线。
- Alertmanager 与 Mailpit 的管理端口只绑定 `127.0.0.1`。

## 后果

- 增加 Alertmanager 和 Mailpit 两个容器及配置，整体复杂度上升。
- 需要持续维护阈值、抑制/静默规则和通知渠道，避免告警疲劳。
- 故障可以发现得更快，并通过 `trace_id` 与日志、trace 联动定位。

## 备选方案

- **Grafana Alerting**：配置集中在一个 UI，但与 Grafana 耦合，不方便练习 Alertmanager 的分组、去重、静默机制。
- **云告警服务**：节省运维，但依赖外部平台，不符合本地完整实践的目标。
