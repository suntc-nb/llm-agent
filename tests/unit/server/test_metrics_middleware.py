from types import SimpleNamespace
from typing import Any

import pytest
from prometheus_client import CollectorRegistry

from llm_app.core.metrics import create_metrics  # 注意：以 metrics.py 当前实际函数名为准
from llm_app.server.metrics_middleware import MetricsMiddleware


def make_scope(
    *,
    scope_type: str = 'http',
    method: str = 'GET',
    path: str = '/api/health',
) -> dict[str, Any]:
    """构造最小 ASGI scope。"""
    return {
        'type': scope_type,
        'method': method,
        'path': path,
        'headers': [],
    }


async def dummy_receive() -> dict[str, Any]:
    """假 receive，当前用例中不会被读取。"""
    return {'type': 'http.request'}


async def dummy_send(message: dict[str, Any]) -> None:
    """假 send，丢弃发送的消息即可。"""
    return None


async def test_metrics_middleware_records_matched_route() -> None:
    """正常 HTTP 请求记录路由模板、状态码和耗时计数。"""
    registry = CollectorRegistry()
    metrics = create_metrics(registry)

    async def fake_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        # 模拟 FastAPI 路由匹配后写入 scope['route']
        scope['route'] = SimpleNamespace(path='/api/health')
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'ok'})

    middleware = MetricsMiddleware(fake_app, metrics=metrics)
    await middleware(make_scope(), dummy_receive, dummy_send)

    assert (
        registry.get_sample_value(
            'http_requests_total',
            {'method': 'GET', 'path': '/api/health', 'status': '200'},
        )
        == 1.0
    )
    assert (
        registry.get_sample_value(
            'http_request_duration_seconds_count',
            {'method': 'GET', 'path': '/api/health'},
        )
        == 1.0
    )


async def test_metrics_middleware_records_unmatched_route() -> None:
    """正常 HTTP 请求记录路由模板、状态码和耗时计数。"""
    registry = CollectorRegistry()
    metrics = create_metrics(registry)

    async def fake_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        # 模拟 FastAPI 路由匹配后写入 scope['route']
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'ok'})

    middleware = MetricsMiddleware(fake_app, metrics=metrics)
    await middleware(make_scope(), dummy_receive, dummy_send)

    assert (
        registry.get_sample_value(
            'http_requests_total',
            {'method': 'GET', 'path': 'unmatched', 'status': '200'},
        )
        == 1.0
    )


async def test_metrics_middleware_skips_metrics_path() -> None:
    """抓取 /metrics 本身不产生自定义请求指标。"""
    registry = CollectorRegistry()
    metrics = create_metrics(registry)

    async def fake_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})

    middleware = MetricsMiddleware(fake_app, metrics=metrics)
    await middleware(make_scope(path='/metrics'), dummy_receive, dummy_send)

    assert (
        registry.get_sample_value(
            'http_requests_total',
            {'method': 'GET', 'path': '/metrics', 'status': '200'},
        )
        is None
    )

    await middleware(make_scope(scope_type='lifespan'), dummy_receive, dummy_send)

    # 没有任何 http_requests_total 样本
    assert (
        registry.get_sample_value(
            'http_requests_total',
            {'method': 'GET', 'path': '/api/health', 'status': '200'},
        )
        is None
    )


async def test_metrics_middleware_records_500_on_exception() -> None:
    """应用抛出异常时异常继续向上抛，但指标记录为 500。"""
    registry = CollectorRegistry()
    metrics = create_metrics(registry)

    async def failing_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise RuntimeError('boom')

    middleware = MetricsMiddleware(failing_app, metrics=metrics)

    with pytest.raises(RuntimeError, match='boom'):
        await middleware(make_scope(), dummy_receive, dummy_send)

    assert (
        registry.get_sample_value(
            'http_requests_total',
            {'method': 'GET', 'path': 'unmatched', 'status': '500'},
        )
        == 1.0
    )
