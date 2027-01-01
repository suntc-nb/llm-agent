# ADR-0004: 可观测性技术栈

## 状态

Accepted（Phase 7 落地）

## 背景

仅有应用日志无法回答“请求慢在哪、错误率多少、一次请求经过了哪些服务”。项目需要同时覆盖指标、日志和链路追踪，并能在单机环境运行。

## 决策

- **指标**：Prometheus 采集应用、`node_exporter`（主机）和 `cAdvisor`（容器）指标。
- **日志**：应用输出 JSON 日志，由 Alloy 采集并写入 Loki。
- **链路**：应用通过 OpenTelemetry SDK 上报 OTLP，Alloy 转发到 Tempo。
- **展示**：Grafana 统一查询 Prometheus、Loki、Tempo。
- **采集器**：Grafana Alloy 同时承担日志和 trace 的接收与转发。
- 指标标签禁止使用 `user_id`、`request_id` 等高基数维度。

## 后果

- 单机需要额外运行 6 个可观测性容器，资源开销明显增加。
- 需要维护仪表盘、告警规则和数据保留策略。
- 日志、指标、trace 通过 `request_id` / `trace_id` 关联，排障效率提升。
- 本地学习成本较高，但覆盖了完整的可观测性链路。

## 备选方案

- **ELK**：日志能力强，但资源占用和运维复杂度更高。
- **只上 Prometheus + Grafana**：简单，但缺少日志聚合和链路追踪。
- **云厂商 SaaS**：省运维，但不符合本地完整实践的目标。

```markdown
实现与运维说明见 [可观测性文档](../observability.md)。
```
