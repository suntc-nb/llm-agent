import pytest
from prometheus_client import CollectorRegistry, generate_latest

from llm_app.core.metrics import Metrics, create_metrics


def _fresh_metrics() -> tuple[Metrics, CollectorRegistry]:
    """创建新的metrics和registry

    Returns:
        tuple[Metrics,CollectorRegistry]: 返回Metrics和registry元组
    """
    registry = CollectorRegistry()
    return create_metrics(registry), registry


# 测试1 Counter 上报与查询


def test_http_requests_counter() -> None:
    metrics, registry = _fresh_metrics()

    metrics.http_requests.labels(method='GET', path='/api/health', status='200').inc()

    value_1 = registry.get_sample_value(
        'http_requests_total',
        {
            'method': 'GET',
            'path': '/api/health',
            'status': '200',
        },
    )
    assert value_1 == 1.0

    metrics.http_requests.labels(method='GET', path='/api/health', status='200').inc(2)

    value_2 = registry.get_sample_value(
        'http_requests_total',
        {
            'method': 'GET',
            'path': '/api/health',
            'status': '200',
        },
    )
    assert value_2 == 3.0


# 测试2: Histogram的_count和_sum


def test_http_request_duration_histogram() -> None:
    metrics, registry = _fresh_metrics()

    labels = {
        'method': 'GET',
        'path': '/api/health',
    }

    metrics.http_request_duration.labels(**labels).observe(0.25)

    count = registry.get_sample_value(
        'http_request_duration_seconds_count',
        labels,
    )
    total = registry.get_sample_value(
        'http_request_duration_seconds_sum',
        labels,
    )

    assert count == 1.0
    assert total == pytest.approx(0.25)


# 测试3:无标签指标


def test_llm_first_token_histogram() -> None:
    metrics, registry = _fresh_metrics()

    metrics.llm_first_token.observe(0.4)

    assert registry.get_sample_value('llm_first_token_seconds_count') == 1.0
    assert registry.get_sample_value('llm_first_token_seconds_sum') == pytest.approx(0.4)


# 测试 4：带 label 的 Counter（区分命中/未命中）


def test_session_memory_cache_labels() -> None:
    metrics, registry = _fresh_metrics()

    metrics.session_memory_cache.labels(result='hit').inc()
    metrics.session_memory_cache.labels(result='miss').inc(2)

    assert registry.get_sample_value('session_memory_cache_total', {'result': 'hit'}) == 1.0
    assert registry.get_sample_value('session_memory_cache_total', {'result': 'miss'}) == 2.0


# 测试 5：generate_latest 能输出文本


def test_generate_latest_contains_metric_names() -> None:
    metrics, registry = _fresh_metrics()
    metrics.http_requests.labels(method='GET', path='/api/health', status='200').inc()

    output = generate_latest(registry).decode('utf-8')

    assert '# TYPE http_requests_total counter' in output
    assert 'http_requests_total' in output
    assert 'http_request_duration_seconds' in output
