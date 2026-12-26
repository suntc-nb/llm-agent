import asyncio
import json
import logging
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Self
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from llm_app.core.context import reset_request_id, set_request_id
from llm_app.core.exceptions import ExternalServiceError
from llm_app.server import app as app_module
from llm_app.server.app import chat_stream_generator


class FakeMemory:
    def __init__(self) -> None:
        self.messages = [{'role': 'user', 'content': 'hello'}]
        self.added: list[tuple[str, str]] = []

    def get_messages(self) -> list[dict[str, str]]:
        return self.messages

    def add_message(self, role: str, content: str) -> None:
        self.added.append((role, content))


class FakeStore:
    def __init__(self) -> None:
        self.saved: list[tuple[str, list[dict[str, str]]]] = []

    async def save(self, session_id: str, memory) -> None:
        self.saved.append((session_id, memory.get_messages()))


class FailingStore:
    async def save(self, session_id: str, memory) -> None:
        raise RedisError('redis save failed')


class FailingDeleteStore:
    async def delete(self, session_id: str) -> None:
        raise RedisError('redis delete failed')


class FailingSession:
    """commit 时抛出 SQLAlchemyError 的数据库会话替身。"""

    def __init__(self) -> None:
        self.added: list[object] = []
        self.closed = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.closed = True

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        raise SQLAlchemyError('db commit failed')


def decode_events(chunks: list[str]) -> list[tuple[str, dict]]:
    """把SSE文本解码成[(event_name,data),...]

    Args:
        chunks (list[str]): 分块推送的event信息

    Returns:
        list[tuple[str,dict]]: 解码后的消息
    """
    events: list[tuple[str, dict]] = []
    for chunk in chunks:
        name = 'message'
        data = None
        for line in chunk.strip().splitlines():
            if line.startswith('event:'):
                name = line.removeprefix('event:').strip()
            elif line.startswith('data:'):
                data = json.loads(line.removeprefix('data:').strip())

        if data is not None:
            events.append((name, data))
    return events


class NormalLlm:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def astream_chat(self, client, messages) -> AsyncIterator[str]:
        yield 'data: {"choices":[{"delta":{"content":"h"}}]}'
        yield 'data: {"choices":[{"delta":{"content":"e"}}]}'
        yield 'data: {"choices":[{"delta":{"content":"l"}}]}'
        yield 'data: {"choices":[{"delta":{"content":"l"}}]}'
        yield 'data: {"choices":[{"delta":{"content":"o"}}]}'
        yield 'data: [DONE]'


async def test_normal_stream_yields_tokens_and_done(monkeypatch) -> None:
    # TODO:
    # 1. monkeypatch app_module.get_settings -> lambda: object()
    # 2. monkeypatch app_module.CommonLlmApi -> NormalLlm
    # 3. monkeypatch app_module._save_assistant_message -> 记录调用并返回 True
    # 4. 构造 FakeMemory，消费完生成器
    # 5. 断言事件序列 == [('token',{'content':'你'}), ('token',{'content':'好'}), ('done',{})]
    # 6. 断言保存内容为 'hello'，memory.added 含 ('assistant','hello')

    saved: list[str] = []

    async def fake_save(session_id, content) -> bool:
        saved.append(content)
        return True

    monkeypatch.setattr(app_module, 'get_settings', lambda: object(), raising=True)
    monkeypatch.setattr(app_module, 'CommonLlmApi', NormalLlm)
    monkeypatch.setattr(app_module, '_save_assistant_message', fake_save)

    memory = FakeMemory()
    store = FakeStore()
    gen = chat_stream_generator(
        client=Mock(spec=httpx.AsyncClient),
        session_id='test-01',
        memory=memory,  # pyright: ignore[reportArgumentType]
        store=store,  # pyright: ignore[reportArgumentType]
    )
    chunks = [chunk async for chunk in gen]

    events = decode_events(chunks=chunks)
    # print(events)
    # print(memory.messages)
    assert events == [
        ('token', {'content': 'h'}),
        ('token', {'content': 'e'}),
        ('token', {'content': 'l'}),
        ('token', {'content': 'l'}),
        ('token', {'content': 'o'}),
        ('done', {}),
    ]
    assert saved == ['hello']
    assert memory.added == [('assistant', 'hello')]

    assert len(store.saved) == 1
    assert store.saved[0][0] == 'test-01'


class FailingLlm:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def astream_chat(self, client, messages) -> AsyncIterator[str]:
        yield 'data: {"choices":[{"delta":{"content":"部分"}}]}'
        raise ExternalServiceError(
            '上游超时',
            details={'upstream_status': 504},
            internal_details={'upstream_body': 'SUPER_SECRET_TEST'},
        )


async def test_upstream_error_emits_app_err_then_done(
    monkeypatch, caplog: pytest.LogCaptureFixture
) -> None:
    # TODO:
    # 1. 套上 set_request_id('rid-sse')，结束时 reset
    # 2. monkeypatch 假 LLM 和假保存
    # 3. 收集 chunks 并解码
    # 4. 断言事件名为 token -> app_err -> done
    # 5. app_err 的 data 有友好 error 文案和 request_id='rid-sse'
    # 6. 'SUPER_SECRET' 不在 ''.join(chunks) 里（内部细节只进日志）
    # 7. caplog 里有一条 ERROR，error_code='LLM_STREAM_FAILED'，
    #    且 upstream_body='SUPER_SECRET'

    rid_token = set_request_id('rid-test-failed-001')

    # Mock 保存函数：return_value=True 模拟保存成功
    mock_save = AsyncMock(return_value=True)
    # mock 配置返回哑对象
    mock_settings = Mock()

    with (
        patch.object(app_module, 'get_settings', return_value=mock_settings),
        patch.object(app_module, 'CommonLlmApi', FailingLlm),
        patch.object(app_module, '_save_assistant_message', mock_save),
        caplog.at_level(logging.ERROR, logger='llm_app.server.app'),
    ):
        memory = FakeMemory()
        store = FakeStore()
        try:
            gen = chat_stream_generator(
                client=Mock(spec=httpx.AsyncClient),
                session_id='test-01',
                memory=memory,  # pyright: ignore[reportArgumentType]
                store=store,  # pyright: ignore[reportArgumentType]
            )
            chunks = [chunk async for chunk in gen]
        finally:
            reset_request_id(rid_token)

        events = decode_events(chunks=chunks)
        records = [
            r
            for r in caplog.records
            if r.name == 'llm_app.server.app' and r.levelno == logging.ERROR
        ]
        # print(events, records[0].getMessage())

        # events_set = {k[0] for k in events}
        # assert events_set == {'token', 'app_err', 'done'}
        event_app_err = next((k[1] for k in events if k[0] == 'app_err'), {})

        assert [name for name, _ in events] == ['token', 'app_err', 'done']
        assert event_app_err['error'] == 'LLM 服务暂时不可用，请稍后重试'
        assert event_app_err['request_id'] == 'rid-test-failed-001'

        assert 'SUPER_SECRET' not in ''.join(chunks)

        mock_save.assert_called_once()
        saved_args = mock_save.call_args.args
        assert saved_args[0] == 'test-01'
        assert saved_args[1] == '部分'
        assert memory.added == [('assistant', '部分')]

        assert len(records) == 1
        assert getattr(records[0], 'error_code', None) == 'LLM_STREAM_FAILED'
        assert getattr(records[0], 'upstream_body', None) == 'SUPER_SECRET_TEST'


class HangingLlm:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def astream_chat(self, client, messages) -> AsyncIterator[str]:
        yield 'data: {"choices":[{"delta":{"content":"部分"}}]}'
        await asyncio.sleep(3600)


async def test_aclose_mid_stream_saves_partial_without_runtime_error(monkeypatch) -> None:
    saved: list[str] = []

    async def fake_save(session_id, content) -> bool:
        saved.append(content)
        return True

    # TODO: monkeypatch get_settings / CommonLlmApi / _save_assistant_message
    monkeypatch.setattr(app_module, 'get_settings', lambda: object(), raising=True)
    monkeypatch.setattr(app_module, 'CommonLlmApi', HangingLlm, raising=True)
    monkeypatch.setattr(app_module, '_save_assistant_message', fake_save)

    memory = FakeMemory()
    store = FakeStore()
    gen = chat_stream_generator(client=Mock(), session_id='s1', memory=memory, store=store)  # pyright: ignore[reportArgumentType]
    first = await gen.__anext__()

    assert 'event: token' in first

    await gen.aclose()  # 关键：这里以前会抛 RuntimeError

    assert saved == ['部分']


async def test_save_failure_logs_but_still_sends_done(
    monkeypatch, caplog: pytest.LogCaptureFixture
) -> None:
    """保存返回 False 时仍发送 done、不更新内存/Redis，也不重复记错误日志。"""
    # TODO:
    # 1. _save_assistant_message 返回 False
    # 2. 消费完整生成器
    # 3. 断言最后一个事件是 ('done', {})
    # 4. 断言没有 warning 事件（finally 里不许 yield）
    # 5. 断言只有 LLM 流失败日志，没有重复的 ASSISTANT_MESSAGE_SAVE_FAILED

    rid_token = set_request_id('rid-test-failed-save')
    mock_save = AsyncMock(return_value=False)
    mock_settings = Mock()
    caplog.set_level(logging.ERROR, logger='llm_app.server.app')

    with (
        patch.object(app_module, 'get_settings', return_value=mock_settings),
        patch.object(app_module, 'CommonLlmApi', FailingLlm),
        patch.object(app_module, '_save_assistant_message', mock_save),
    ):
        try:
            memory = FakeMemory()
            store = FakeStore()
            gen = chat_stream_generator(
                client=Mock(),
                session_id='test-save-fail',
                memory=memory,  # pyright: ignore[reportArgumentType]
                store=store,  # pyright: ignore[reportArgumentType]
            )
            chunks = [chunk async for chunk in gen]
        finally:
            reset_request_id(rid_token)

        events = decode_events(chunks=chunks)
        records = [
            r
            for r in caplog.records
            if r.name == 'llm_app.server.app' and r.levelno == logging.ERROR
        ]

        assert [name for name, _ in events] == ['token', 'app_err', 'done']
        assert events[-1] == ('done', {})

        mock_save.assert_called()
        assert mock_save.return_value is False
        assert mock_save.call_args.args[0:2] == ('test-save-fail', '部分')

        assert memory.added == []
        assert store.saved == []

        assert len(records) == 1
        assert getattr(records[0], 'error_code', None) == 'LLM_STREAM_FAILED'
        assert not any(
            getattr(r, 'error_code', None) == 'ASSISTANT_MESSAGE_SAVE_FAILED' for r in records
        )


class NoisyLlm:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def astream_chat(self, client, messages) -> AsyncIterator[str]:
        yield ': heartbeat'
        yield 'event: ping'
        yield 'data: not-json'
        yield 'data: {"choices":[{"delta":{"content":"好"}}]}'
        yield 'data: [DONE]'


async def test_invalid_lines_are_skipped(monkeypatch) -> None:
    # TODO: 断言只有一条 token 和一条 done，且不抛异常
    mock_settings = Mock()
    mock_save = AsyncMock(return_value=True)

    with (
        patch.object(app_module, 'get_settings', mock_settings),
        patch.object(app_module, 'CommonLlmApi', NoisyLlm),
        patch.object(app_module, '_save_assistant_message', mock_save),
    ):
        store = FakeStore()
        gen = chat_stream_generator(
            client=Mock(),
            session_id='test-noise-json',
            memory=FakeMemory(),  # pyright: ignore[reportArgumentType]
            store=store,  # pyright: ignore[reportArgumentType]
        )

        chunks = [chunk async for chunk in gen]

        events = decode_events(chunks=chunks)

        assert [name for name, _ in events] == ['token', 'done']


async def test_redis_save_failure_logs_but_still_sends_done(monkeypatch, caplog) -> None:
    mock_save = AsyncMock(return_value=True)
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')

    with (
        patch.object(app_module, 'get_settings', return_value=Mock()),
        patch.object(app_module, 'CommonLlmApi', NoisyLlm),
        patch.object(app_module, '_save_assistant_message', mock_save),
    ):
        gen = chat_stream_generator(
            client=Mock(),
            session_id='test-redis-fail',
            memory=FakeMemory(),  # pyright: ignore[reportArgumentType]
            store=FailingStore(),  # pyright: ignore[reportArgumentType]
        )
        chunks = [chunk async for chunk in gen]

    events = decode_events(chunks=chunks)
    warnings = [
        r
        for r in caplog.records
        if r.name == 'llm_app.server.app' and r.levelno == logging.WARNING
    ]

    assert [name for name, _ in events] == ['token', 'done']
    assert any(getattr(r, 'error_code', None) == 'SESSION_MEMORY_SAVE_FAILED' for r in warnings)


async def test_persist_assistant_message_success() -> None:
    memory = FakeMemory()
    store = FakeStore()

    with patch.object(app_module, '_save_assistant_message', AsyncMock(return_value=True)):
        await app_module._persist_assistant_message(
            's1',
            '你好',
            memory,  # pyright: ignore[reportArgumentType]
            store,  # pyright: ignore[reportArgumentType]
        )

    assert memory.added == [('assistant', '你好')]
    assert len(store.saved) == 1
    assert store.saved[0][0] == 's1'


async def test_persist_assistant_message_save_failure(caplog: pytest.LogCaptureFixture) -> None:
    """保存返回 False 时不更新内存和 Redis，也不再重复记录错误日志。"""
    caplog.set_level(logging.ERROR, logger='llm_app.server.app')
    memory = FakeMemory()
    store = FakeStore()

    with patch.object(app_module, '_save_assistant_message', AsyncMock(return_value=False)):
        await app_module._persist_assistant_message(
            's1',
            '你好',
            memory,  # pyright: ignore[reportArgumentType]
            store,  # pyright: ignore[reportArgumentType]
        )

    assert memory.added == []
    assert store.saved == []
    errors = [
        r for r in caplog.records if r.name == 'llm_app.server.app' and r.levelno == logging.ERROR
    ]
    assert errors == []


async def test_save_assistant_message_logs_on_sqlalchemy_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """落库抛出 SQLAlchemyError 时返回 False 并记录 ASSISTANT_MESSAGE_SAVE_FAILED。"""
    caplog.set_level(logging.ERROR, logger='llm_app.server.app')
    fake_session = FailingSession()

    with patch.object(app_module, 'SessionLocal', lambda: fake_session):
        result = await app_module._save_assistant_message('s1', '你好')

    assert result is False
    assert len(fake_session.added) == 1
    assert fake_session.closed is True
    errors = [
        r for r in caplog.records if r.name == 'llm_app.server.app' and r.levelno == logging.ERROR
    ]
    assert len(errors) == 1
    assert getattr(errors[0], 'error_code', None) == 'ASSISTANT_MESSAGE_SAVE_FAILED'
    assert getattr(errors[0], 'exception_type', None) == 'SQLAlchemyError'
    assert getattr(errors[0], 'session_id', None) == 's1'


async def test_persist_assistant_message_redis_failure_logs_warning(caplog) -> None:
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')
    memory = FakeMemory()

    with patch.object(app_module, '_save_assistant_message', AsyncMock(return_value=True)):
        await app_module._persist_assistant_message(
            's1',
            '你好',
            memory,  # pyright: ignore[reportArgumentType]
            FailingStore(),  # pyright: ignore[reportArgumentType]
        )

    assert memory.added == [('assistant', '你好')]
    warnings = [
        r
        for r in caplog.records
        if r.name == 'llm_app.server.app' and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert getattr(warnings[0], 'error_code', None) == 'SESSION_MEMORY_SAVE_FAILED'


async def test_delete_session_memory_logs_on_redis_error(caplog) -> None:
    caplog.set_level(logging.WARNING, logger='llm_app.server.app')

    await app_module._delete_session_memory(
        FailingDeleteStore(),  # pyright: ignore[reportArgumentType]
        'test-del',
    )

    assert any(
        getattr(r, 'error_code', None) == 'SESSION_MEMORY_DELETE_FAILED' for r in caplog.records
    )
