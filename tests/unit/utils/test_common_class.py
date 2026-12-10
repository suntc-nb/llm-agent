from collections.abc import AsyncIterator

import httpx
import pytest
import requests
from pydantic import SecretStr
from rich.console import Console

from llm_app.core.config import LLMSettings
from llm_app.core.exceptions import ExternalServiceError
from llm_app.utils import common_class
from llm_app.utils.common_class import CommonLlmApi


@pytest.fixture
def llm() -> CommonLlmApi:
    settings = LLMSettings(
        api_key=SecretStr('test-key'), zai_url='http://llm.test/chat', model_name='test-model'
    )
    return CommonLlmApi(settings, temperature=0.5, top_p=0.9)


@pytest.fixture
def console() -> Console:
    return Console()


# 1. 纯函数：headers / payload


def test_build_headers(llm: CommonLlmApi) -> None:
    # TODO: Authorization 是 'Bearer test-key'，Content-Type 正确
    headers = llm._build_headers()

    assert headers.get('Authorization') == 'Bearer test-key'
    assert headers.get('Content-Type') == 'application/json'


def test_build_payload(llm: CommonLlmApi) -> None:
    messages = [{'role': 'user', 'content': 'hi'}]
    # TODO: 断言 model/messages/temperature/top_p/stream

    payload = llm._build_payload(messages=messages)

    assert payload.get('model') == 'test-model'
    assert payload.get('messages') == [{'role': 'user', 'content': 'hi'}]
    assert payload.get('temperature') == 0.5
    assert payload.get('top_p') == 0.9
    assert payload.get('stream')


# 2. 异步 astream_chat()：正常 / 500 / 超时 / 连接失败


async def test_astream_chat_yields_lines(llm: CommonLlmApi, console: Console) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'data: {"a": 1}\n\ndata: [DONE]\n\n')

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        lines = [
            line async for line in llm.astream_chat(client, [{'role': 'user', 'content': 'hi'}])
        ]

    # console.print(lines)

    # TODO: 断言 'data: {"a": 1}' 和 'data: [DONE]' 都在 lines 里
    assert 'data: {"a": 1}' in lines
    assert 'data: [DONE]' in lines


async def test_astream_chat_maps_http_error(llm: CommonLlmApi, console: Console) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b'upstream boom')

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ExternalServiceError) as exc_info:
            async for _ in llm.astream_chat(client, [{'role': 'user', 'content': 'hi'}]):
                pass

    err = exc_info.value

    # console.print(vars(err))
    # TODO: err.details == {'upstream_status': 500}
    # TODO: err.internal_details == {'upstream_body': 'upstream boom'}

    assert err.details == {'upstream_status': 500}
    assert err.internal_details == {'upstream_body': 'upstream boom'}


async def test_astream_chat_maps_timeout(llm: CommonLlmApi) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout('timeout', request=request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ExternalServiceError, match='超时') as exc_info:
            async for _ in llm.astream_chat(client, [{'role': 'user', 'content': 'hi'}]):
                pass

    # TODO: isinstance(exc_info.value.__cause__, httpx.ReadTimeout)
    assert isinstance(exc_info.value.__cause__, httpx.ReadTimeout)


async def test_astream_chat_maps_connection_error(llm: CommonLlmApi, console: Console) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('refused', request=request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ExternalServiceError, match='连接失败') as exc_info:
            async for _ in llm.astream_chat(client, [{'role': 'user', 'content': 'hi'}]):
                pass

    console.print(vars(exc_info.value))
    # TODO: 同上，断言消息包含 '连接失败'，__cause__ 是 ConnectError
    assert isinstance(exc_info.value.__cause__, httpx.ConnectError)
