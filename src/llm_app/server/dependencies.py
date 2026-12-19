from __future__ import annotations

import httpx
from fastapi import Request
from redis.asyncio import Redis

from llm_app.utils.session_memory import SessionMemoryStore

__all__ = ['get_http_client', 'get_redis', 'get_session_store']


def get_http_client(request: Request) -> httpx.AsyncClient:
    """取出 lifespan 中创建的共享 HTTP 客户端。

    Args:
        request: 当前请求对象，用于访问应用实例状态。

    Returns:
        httpx.AsyncClient: 应用级共享客户端。
    """
    return request.app.state.http_client


def get_redis(request: Request) -> Redis:
    """取出 lifespan 中创建的共享 Redis 客户端。

    Args:
        request: 当前请求对象，用于访问应用实例状态。

    Returns:
        Redis: 应用级共享异步客户端。
    """
    return request.app.state.redis


def get_session_store(request: Request) -> SessionMemoryStore:
    """取出 lifespan 中创建的会话记忆存储。

    Args:
        request: 当前请求对象，用于访问应用实例状态。

    Returns:
        SessionMemoryStore: 应用级共享会话记忆存储。
    """
    return request.app.state.session_store
