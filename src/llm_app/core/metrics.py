from dataclasses import dataclass

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

# HTTP 请求耗时桶：毫秒级到 5 分钟，覆盖 SSE 长连接
HTTP_DURATION_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0)

# LLM 流式耗时 / 首 token 延迟桶：秒级到 5 分钟
LLM_DURATION_BUCKETS = (0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0)


@dataclass
class Metrics:
    http_requests: Counter  # HTTP请求总数
    http_request_duration: Histogram  # HTTP耗时
    chat_streams: Counter  # SSE对话流结果,success or error
    llm_stream_duration: Histogram  # 流生成耗时
    llm_first_token: Histogram  # 首token延迟TTFT
    session_memory_cache: Counter  # Redis命中hit/未命中miss


def create_metrics(registry: CollectorRegistry) -> Metrics:
    """构建指标schema

    Args:
        registry (CollectorRegistry): 独立的注册器

    Returns:
        Metrics: 自定义的指标schema
    """
    return Metrics(
        http_requests=Counter(
            'http_requests_total', 'HTTP请求总数', ['method', 'path', 'status'], registry=registry
        ),
        http_request_duration=Histogram(
            'http_request_duration_seconds',
            'HTTP耗时',
            ['method', 'path'],
            buckets=HTTP_DURATION_BUCKETS,
            registry=registry,
        ),
        chat_streams=Counter(
            'chat_streams_total',
            'SSE对话流的结果统计,success or error',
            ['outcome'],
            registry=registry,
        ),
        llm_stream_duration=Histogram(
            'llm_stream_duration_seconds',
            '流生成耗时',
            ['outcome'],
            buckets=LLM_DURATION_BUCKETS,
            registry=registry,
        ),
        llm_first_token=Histogram(
            'llm_first_token_seconds',
            '首token延迟TTFT',
            buckets=LLM_DURATION_BUCKETS,
            registry=registry,
        ),
        session_memory_cache=Counter(
            'session_memory_cache_total', 'Redis命中与未命中', ['result'], registry=registry
        ),
    )


REGISTRY = CollectorRegistry()
METRICS = create_metrics(REGISTRY)


def render_metrics() -> bytes:
    """把 registry 里所有指标，打包成 Prometheus 标准文本格式

    Returns:
        bytes: 返回 bytes，UTF-8 编码的文本
    """
    return generate_latest(REGISTRY)
