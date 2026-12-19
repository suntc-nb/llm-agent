from __future__ import annotations

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, cast

from redis.asyncio import Redis

from llm_app.utils.common_function import TokenSlidingChatMemory

__all__ = ['SessionMemoryStore']

logger = logging.getLogger(__name__)

SESSION_TTL_SECONDS = 7200
SESSION_MAX_TOTAL_TOKENS = 64000
LOCK_TIMEOUT_SECONDS = 10
LOCK_BLOCKING_TIMEOUT_SECONDS = 5


class SessionMemoryStore:
    """基于 Redis 的会话记忆存储。"""

    def __init__(
        self,
        redis: Redis,
        *,
        ttl_seconds: int = SESSION_TTL_SECONDS,
        max_total_tokens: int = SESSION_MAX_TOTAL_TOKENS,
    ) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds
        self.max_total_tokens = max_total_tokens

    @staticmethod
    def _key(session_id: str) -> str:
        return f'session:{session_id}:messages'

    @staticmethod
    def _lock_key(session_id: str) -> str:
        return f'session:{session_id}:lock'

    @asynccontextmanager
    async def lock(self, session_id: str) -> AsyncGenerator[None, None]:
        """获取会话级分布式锁，防止多实例并发重建记忆。

        Args:
            session_id: 会话 ID。

        Yields:
            None: 持有锁期间的控制权。
        """
        redis_lock = self.redis.lock(
            self._lock_key(session_id),
            timeout=LOCK_TIMEOUT_SECONDS,
            blocking_timeout=LOCK_BLOCKING_TIMEOUT_SECONDS,
        )
        async with redis_lock:
            yield

    async def load(self, session_id: str) -> TokenSlidingChatMemory | None:
        """读取会话记忆。

        Args:
            session_id: 会话 ID。

        Returns:
            TokenSlidingChatMemory | None: 命中时返回恢复后的记忆，未命中或数据损坏返回 None。
        """
        raw = await self.redis.get(self._key(session_id))

        if raw is None:
            return None
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning('会话记忆JSON损坏,session_id=%s', session_id)
            return None
        if not isinstance(payload, dict):
            logger.warning('会话记忆格式不正确, session_id=%s', session_id)
            return None
        data = cast(dict[str, Any], payload)
        return TokenSlidingChatMemory.from_dict(data, max_total_tokens=self.max_total_tokens)

    async def save(self, session_id: str, memory: TokenSlidingChatMemory) -> None:
        """写入会话记忆并刷新 TTL。

        Args:
            session_id: 会话 ID。
            memory: 待保存的会话记忆。
        """
        payload = json.dumps(memory.to_dict(), ensure_ascii=False)
        await self.redis.set(self._key(session_id), payload, ex=self.ttl_seconds)

    async def delete(self, session_id: str) -> None:
        """删除会话记忆。

        Args:
            session_id: 会话 ID。
        """
        await self.redis.delete(self._key(session_id))
