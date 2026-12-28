import logging

# import logging.config
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    # SpanExporter,
)
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

# from opentelemetry.trace import format_span_id, format_trace_id
from llm_app.core.config import TelemetrySettings

logger = logging.getLogger(__name__)

_initialized = False  # True 表示 setup_tracing 已决策过；
_provider: TracerProvider | None = None


def _ensure_traces_endpoint(base: str) -> str:
    """确保 OTLP traces 端点以 /v1/traces 结尾。

    Args:
        base (str): OTLP collector 基础地址，如 ``http://collector:4318``。

    Returns:
        str: 去除多余尾斜杠、补齐 ``/v1/traces`` 后的端点 URL。

    Raises:
        ValueError: 当 base 为空或仅包含空白字符时。
    """
    normalized = base.strip().rstrip('/')
    if not normalized:
        raise ValueError('OTLP traces endpoint base must not be empty')
    suffix = '/v1/traces'
    if normalized.endswith(suffix):
        return normalized
    return f'{normalized}{suffix}'


def build_tracer_provider(settings: TelemetrySettings) -> TracerProvider | None:
    """根据可观测性配置构建 TracerProvider。

    Args:
        settings (TelemetrySettings): 决定导出方式、服务名和 OTLP 地址的配置。

    Returns:
        TracerProvider | None: 关闭追踪时返回 None；否则返回已配置的 provider。

    Raises:
        ValueError: 导出方式为 otlp 但 OTLP 地址为空时。
    """
    if settings.otel_traces_exporter == 'none':
        return None

    provider = TracerProvider(
        resource=Resource.create({'service.name': settings.otel_service_name}),
        sampler=ParentBased(root=TraceIdRatioBased(1.0)),
    )

    if settings.otel_traces_exporter == 'console':
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif settings.otel_traces_exporter == 'otlp':
        endpoint = _ensure_traces_endpoint(settings.otel_exporter_otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))

    return provider


def setup_tracing(settings: TelemetrySettings | None = None) -> TracerProvider | None:
    """初始化全局追踪并注册 TracerProvider。

    Args:
        settings (TelemetrySettings | None): 不传时从环境变量读取配置。

    Returns:
        TracerProvider | None: 关闭追踪时返回 None，否则返回已注册的 provider。
    """
    global _initialized, _provider

    # TODO: 1. 如果 _initialized 已经为 True，直接返回 _provider
    # TODO: 2. settings = settings or TelemetrySettings()
    # TODO: 3. provider = build_tracer_provider(settings)
    # TODO: 4. 如果 provider 不是 None，调用 trace.set_tracer_provider(provider)
    # TODO: 5. 把 provider 存入 _provider，把 _initialized 设为 True
    # TODO: 6. 打一条 info 日志（说明追踪开启还是关闭，不要打印敏感配置）
    # TODO: 7. 返回 provider

    if _initialized:
        return _provider

    settings = settings or TelemetrySettings()

    provider = build_tracer_provider(settings)

    if provider is not None:
        trace.set_tracer_provider(provider)

    _provider = provider
    _initialized = True

    logger.info(
        '链路追踪初始化完成: exporter=%s, service=%s',
        settings.otel_traces_exporter,
        settings.otel_service_name,
    )

    return _provider
