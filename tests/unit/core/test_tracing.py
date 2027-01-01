import pytest
from opentelemetry.sdk.trace import TracerProvider

from llm_app.core import tracing
from llm_app.core.config import TelemetrySettings
from llm_app.core.tracing import _ensure_traces_endpoint, build_tracer_provider, setup_tracing


@pytest.mark.parametrize(
    ('base', 'expected'),
    [
        ('http://collector:4318', 'http://collector:4318/v1/traces'),
        ('http://collector:4318/', 'http://collector:4318/v1/traces'),
        ('http://collector:4318///', 'http://collector:4318/v1/traces'),
        ('http://collector:4318/v1/traces', 'http://collector:4318/v1/traces'),
        ('http://collector:4318/v1/traces/', 'http://collector:4318/v1/traces'),
        ('http://collector:4318/otel', 'http://collector:4318/otel/v1/traces'),
        ('http://collector:4318/otel/', 'http://collector:4318/otel/v1/traces'),
        ('  http://collector:4318  ', 'http://collector:4318/v1/traces'),
    ],
)
def test_ensure_traces_endpoint_normalizes_url(base: str, expected: str) -> None:
    """验证各种基础地址形态都被规范化为唯一的 traces 端点。"""
    assert _ensure_traces_endpoint(base) == expected


@pytest.mark.parametrize('base', ['', '   ', '/'])
def test_ensure_traces_endpoint_rejects_empty_base(base: str) -> None:
    """验证空或仅含空白的 base 抛出 ValueError。"""
    with pytest.raises(ValueError, match='must not be empty'):
        _ensure_traces_endpoint(base)


def _make_settings(**overrides: str) -> TelemetrySettings:
    """构造不读 .env 的 TelemetrySettings，显式参数优先于环境变量。

    Args:
        **overrides (str): 需要覆盖的字段值。

    Returns:
        TelemetrySettings: 用于测试的配置对象。
    """
    defaults = {
        'otel_service_name': 'llm-agent-test',
        'otel_traces_exporter': 'none',
        'otel_exporter_otlp_endpoint': '',
    }
    return TelemetrySettings(_env_file=None, **(defaults | overrides))  # pyright: ignore[reportCallIssue]


def test_settings_read_otel_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 OTEL_* 环境变量能正确映射到 TelemetrySettings 字段。"""
    monkeypatch.setenv('OTEL_SERVICE_NAME', 'llm-agent-test')
    monkeypatch.setenv('OTEL_TRACES_EXPORTER', 'console')
    monkeypatch.setenv('OTEL_EXPORTER_OTLP_ENDPOINT', 'http://alloy:4318')

    settings = TelemetrySettings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert settings.otel_service_name == 'llm-agent-test'
    assert settings.otel_traces_exporter == 'console'
    assert settings.otel_exporter_otlp_endpoint == 'http://alloy:4318'


@pytest.mark.parametrize(
    ('overrides', 'expect_provider'),
    [
        pytest.param({'otel_traces_exporter': 'none'}, False, id='disabled'),
        pytest.param({'otel_traces_exporter': 'console'}, True, id='console'),
        pytest.param(
            {
                'otel_traces_exporter': 'otlp',
                'otel_exporter_otlp_endpoint': 'http://alloy:4318',
            },
            True,
            id='otlp',
        ),
    ],
)
def test_build_tracer_provider(
    overrides: dict[str, str],
    expect_provider: bool,
) -> None:
    """验证不同 exporter 配置下 provider 的构建结果。"""
    provider = build_tracer_provider(_make_settings(**overrides))
    try:
        if expect_provider:
            assert provider is not None
            assert provider.resource.attributes['service.name'] == 'llm-agent-test'
        else:
            assert provider is None
    finally:
        if provider is not None:
            provider.shutdown()


def test_build_tracer_provider_otlp_requires_endpoint() -> None:
    """验证 otlp 模式缺少端点时抛出 ValueError。"""
    settings = _make_settings(otel_traces_exporter='otlp')
    with pytest.raises(ValueError, match='must not be empty'):
        build_tracer_provider(settings)


@pytest.mark.parametrize(
    ('exporter', 'expect_provider'),
    [
        pytest.param('console', True, id='console'),
        pytest.param('none', False, id='disabled'),
    ],
)
def test_setup_tracing_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
    exporter: str,
    expect_provider: bool,
) -> None:
    """验证 setup_tracing 重复调用只决策一次且返回同一结果。"""
    registered: list[TracerProvider] = []

    def fake_set_tracer_provider(provider: TracerProvider) -> None:
        registered.append(provider)

    # 替换全局注册函数，避免真正修改测试进程的全局 provider
    monkeypatch.setattr(tracing.trace, 'set_tracer_provider', fake_set_tracer_provider)
    # 重置模块级状态，保证本测试不依赖其他测试的执行顺序
    monkeypatch.setattr(tracing, '_initialized', False)
    monkeypatch.setattr(tracing, '_provider', None)

    settings = _make_settings(otel_traces_exporter=exporter)
    first = setup_tracing(settings)
    try:
        second = setup_tracing(settings)

        assert second is first
        assert tracing._initialized is True
        assert tracing._provider is first
        if expect_provider:
            assert first is not None
            assert registered == [first]
        else:
            assert first is None
            assert registered == []
    finally:
        if first is not None:
            first.shutdown()
