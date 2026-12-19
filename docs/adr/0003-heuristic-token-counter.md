# ADR-0003: 使用启发式 TokenCounter

## 状态

Accepted（Phase 2 已落地）

## 背景

当前使用 HuggingFace tokenizer 计算 token，间接依赖 `transformers` 和 `torch`。这两个包体积大、启动慢，本项目不需要精确到模型级别的 token 数，只需要一个稳定的滑动窗口预算。

## 决策

- 定义统一的 `TokenCounter` 接口：
  - `count(text: str) -> int`
  - `count_messages(messages: list[dict[str, str]]) -> int`
- 采用启发式估算：
  - 中日韩字符：每个字符约 1 token。
  - 其他字符：每 4 个字符约 1 token。
  - 每条消息增加固定开销，并对结果乘以安全系数。
- 滑动窗口按估算值裁剪，保留安全余量，避免超过模型上限。
- 移除 `torch` 和 `transformers` 依赖。

## 后果

- token 数是近似值，不是模型真实分词结果。
- 服务启动时间和镜像体积显著下降。
- 后续如需精确计数，可以在不改调用方的前提下替换实现。

## 备选方案

- **继续使用 HuggingFace tokenizer**：精确，但依赖重、启动慢。
- **使用 tiktoken**：轻量，但只适用于 OpenAI 系列模型。
- **调用上游 tokenizer 接口**：精确，但增加网络依赖和延迟。
