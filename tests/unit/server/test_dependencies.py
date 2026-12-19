from types import SimpleNamespace
from typing import cast

from fastapi import Request

from llm_app.server.dependencies import get_http_client, get_redis, get_session_store


def make_request(state: SimpleNamespace) -> Request:
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    return cast(Request, request)


def test_get_http_client_returns_shared_client() -> None:
    client = object()
    request = make_request(SimpleNamespace(http_client=client))

    assert get_http_client(request) is client


def test_get_redis_returns_shared_client() -> None:
    redis = object()
    request = make_request(SimpleNamespace(redis=redis))

    assert get_redis(request) is redis


def test_get_session_store_returns_shared_store() -> None:
    store = object()
    request = make_request(SimpleNamespace(session_store=store))

    assert get_session_store(request) is store
