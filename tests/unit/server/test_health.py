import asyncio
import json
import logging

import pytest
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from llm_app.server import app as app_module


class FakeDb:
    """可用的假数据库会话。"""

    async def execute(self, _statement: object) -> None:
        """模拟 SELECT 1 执行成功。"""
        return None


class FailingDb:
    """执行查询时抛 SQLAlchemyError 的假数据库会话。"""

    def __init__(self, message: str = 'db failed') -> None:
        self.message = message

    async def execute(self, _statement: object) -> None:
        """模拟数据库错误，消息中故意放入敏感内容用于断言不泄露。"""
        raise SQLAlchemyError(self.message)


class SlowDb:
    """执行查询一直阻塞的假数据库会话。"""

    async def execute(self, _statement: object) -> None:
        """模拟慢查询，用于触发超时。"""
        await asyncio.sleep(0.1)


class FakeRedis:
    """可用的假 Redis 客户端。"""

    async def ping(self) -> bool:
        """模拟 PING 成功。"""
        return True


class FailingRedis:
    """PING 时抛 RedisError 的假 Redis 客户端。"""

    def __init__(self, message: str = 'redis failed') -> None:
        self.message = message

    async def ping(self) -> bool:
        """模拟 Redis 连接失败。"""
        raise RedisError(self.message)


class SlowRedis:
    """PING 一直阻塞的假 Redis 客户端。"""

    async def ping(self) -> bool:
        """模拟慢响应，用于触发超时。"""
        await asyncio.sleep(0.1)
        return True


async def test_readiness_check_all_ok() -> None:
    """数据库和 Redis 都正常时返回 200 且状态为 ok。"""
    response = await app_module.readiness_check(
        FakeDb(),  # pyright: ignore[reportArgumentType]
        FakeRedis(),  # pyright: ignore[reportArgumentType]
    )

    assert response.status_code == 200
    payload = json.loads(response.body)  # pyright: ignore[reportArgumentType]
    assert payload['status'] == 'ok'
    assert payload['checks'] == {'database': 'ok', 'redis': 'ok'}
    assert isinstance(payload['now'], str)


async def test_readiness_check_database_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """数据库失败时返回 503，并记录 READINESS_CHECK_FAILED 且不泄露异常原文。"""
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')
    secret = 'super-secret-db-password'

    response = await app_module.readiness_check(
        FailingDb(message=f'dsn={secret}'),  # pyright: ignore[reportArgumentType]
        FakeRedis(),  # pyright: ignore[reportArgumentType]
    )

    assert response.status_code == 503
    payload = json.loads(response.body)  # pyright: ignore[reportArgumentType]
    assert payload['status'] == 'unavailable'
    assert payload['checks'] == {'database': 'unavailable', 'redis': 'ok'}

    records = [r for r in caplog.records if r.name == 'llm_app.server.app']
    assert any(getattr(r, 'error_code', None) == 'READINESS_CHECK_FAILED' for r in records)
    assert all(secret not in r.getMessage() for r in caplog.records)


async def test_readiness_check_redis_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Redis 失败时返回 503，数据库状态仍为 ok。"""
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')
    secret = 'super-secret-redis-password'

    response = await app_module.readiness_check(
        FakeDb(),  # pyright: ignore[reportArgumentType]
        FailingRedis(message=f'url=redis://:{secret}@redis:6379'),  # pyright: ignore[reportArgumentType]
    )

    assert response.status_code == 503
    payload = json.loads(response.body)  # pyright: ignore[reportArgumentType]
    assert payload['status'] == 'unavailable'
    assert payload['checks'] == {'database': 'ok', 'redis': 'unavailable'}

    records = [r for r in caplog.records if r.name == 'llm_app.server.app']
    assert any(getattr(r, 'error_code', None) == 'READINESS_CHECK_FAILED' for r in records)
    assert all(secret not in r.getMessage() for r in caplog.records)


async def test_check_database_timeout_returns_false(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """数据库检查超过超时时间时返回 False。"""
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')

    result = await app_module._check_database(
        SlowDb(),  # pyright: ignore[reportArgumentType]
        timeout=0.01,
    )

    assert result is False
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ['数据库就绪检查失败:TimeoutError']
    assert all('Timed out' not in m for m in messages)


async def test_check_redis_timeout_returns_false(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Redis 检查超过超时时间时返回 False。"""
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')

    result = await app_module._check_redis(
        SlowRedis(),  # pyright: ignore[reportArgumentType]
        timeout=0.01,
    )

    assert result is False
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ['Redis 就绪检查失败:TimeoutError']
    assert all('Timed out' not in m for m in messages)
