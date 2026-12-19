from __future__ import annotations

from redis.asyncio import Redis

from llm_app.core.config import RedisSettings

__all__ = ['create_redis_client']


def create_redis_client() -> Redis:
    """创建异步 Redis 客户端，连接在首次命令时按需建立。

    Returns:
        Redis[str]: decode_responses=True 的异步客户端。
    """
    settings = RedisSettings()  # pyright: ignore[reportCallIssue]
    return Redis.from_url(settings.redis_url, decode_responses=True)  # pyright: ignore[reportUnknownMemberType]
