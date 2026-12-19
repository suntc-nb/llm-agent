import json
import logging
from typing import Any, Self, cast

from redis.asyncio import Redis

from llm_app.utils.common_function import TokenSlidingChatMemory
from llm_app.utils.session_memory import SessionMemoryStore


class FakeLock:
    def __init__(self) -> None:
        self.entered = False
        self.exited = False

    async def __aenter__(self) -> Self:
        self.entered = True
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException, tb: Any
    ) -> None:
        self.exited = True


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expirations: dict[str, int | None] = {}
        self.deleted: list[str] = []
        self.lock_args: tuple[str, int | None, int | None] | None = None
        self.last_lock: FakeLock | None = None

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.values[key] = value
        self.expirations[key] = ex
        return True

    async def delete(self, key: str) -> int:
        self.deleted.append(key)
        self.values.pop(key, None)
        return 1

    def lock(
        self,
        name: str,
        timeout: int | None = None,
        blocking_timeout: int | None = None,
    ) -> FakeLock:
        self.lock_args = (name, timeout, blocking_timeout)
        self.last_lock = FakeLock()
        return self.last_lock


async def test_save_and_load_roundtrip() -> None:
    fake = FakeRedis()
    store = SessionMemoryStore(
        cast(Redis, fake),
        ttl_seconds=120,
        max_total_tokens=100,
    )
    memory = TokenSlidingChatMemory(max_total_tokens=100, system_prompt='sys')
    memory.add_message('user', 'hello')
    memory.add_message('assistant', 'Fine,thanks,and you?')

    await store.save('s1', memory)
    loaded = await store.load('s1')

    # print(memory.to_dict())

    assert fake.expirations['session:s1:messages'] == 120
    assert loaded is not None
    assert loaded.get_messages() == memory.get_messages()
    assert loaded.current_total_tokens == memory.current_total_tokens


async def test_load_missing_returns_none() -> None:
    store = SessionMemoryStore(cast(Redis, FakeRedis()))

    assert await store.load('missing') is None


async def test_load_invalid_json_returns_none(caplog) -> None:
    caplog.set_level(logging.WARNING, logger='llm_app.utils.session_memory')
    fake = FakeRedis()
    fake.values['session:bad:messages'] = 'not json'
    store = SessionMemoryStore(cast(Redis, fake))
    results = await store.load('bad')

    rescords = [
        r
        for r in caplog.records
        if r.name == 'llm_app.utils.session_memory' and r.levelno == logging.WARNING
    ]

    assert results is None
    assert 'JSON损坏' in rescords[0].getMessage()


async def test_load_non_dict_json_returns_none(caplog) -> None:
    caplog.set_level(logging.WARNING, logger='llm_app.utils.session_memory')
    fake = FakeRedis()
    fake.values['session:list:messages'] = json.dumps(['x'])
    results = await SessionMemoryStore(cast(Redis, fake)).load('list')

    rescords = [
        r
        for r in caplog.records
        if r.name == 'llm_app.utils.session_memory' and r.levelno == logging.WARNING
    ]

    assert results is None
    assert '格式不正确' in rescords[0].getMessage()


async def test_delete_removes_key() -> None:
    fake = FakeRedis()
    store = SessionMemoryStore(cast(Redis, fake))
    memory = TokenSlidingChatMemory(max_total_tokens=100)
    await store.save('s2', memory)

    await store.delete('s2')

    assert await store.load('s2') is None
    assert fake.deleted == ['session:s2:messages']


async def test_lock_uses_session_scoped_key_and_timeouts() -> None:
    fake = FakeRedis()
    store = SessionMemoryStore(cast(Redis, fake))

    async with store.lock('s1'):
        assert fake.last_lock is not None
        assert fake.last_lock.entered is True

    assert fake.lock_args == ('session:s1:lock', 10, 5)
    assert fake.last_lock is not None
    assert fake.last_lock.exited is True
