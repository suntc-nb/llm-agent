import json
import logging
import sys

import pytest

from llm_app.core import logging as logging_module
from llm_app.core.context import reset_request_id, set_request_id
from llm_app.core.logging import JsonFormatter, RequestIdFilter, setup_logging


def make_record(**attrs) -> logging.LogRecord:
    record = logging.LogRecord(
        name='llm_app.test',
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='hello %s',
        args=('world',),
        exc_info=None,
    )
    for key, value in attrs.items():
        setattr(record, key, value)
    return record


# 测试 1：核心字段


def test_json_formatter_core_fields() -> None:
    record = make_record(request_id='rid-test-fields-001')
    payload = json.loads(JsonFormatter().format(record))

    assert payload.get('level') == record.levelname
    assert payload.get('logger') == record.name
    assert payload.get('message') == 'hello world'
    assert payload.get('request_id') == 'rid-test-fields-001'
    assert isinstance(payload.get('timestamp'), str)
    assert payload['timestamp'] == logging.Formatter().formatTime(record)


# 测试 2：异常堆栈


def test_json_formatter_includes_exception() -> None:
    """try:
        1 / 0
    except ZeroDivisionError:
        record = make_record(exc_info=sys.exc_info())
    else:
        pytest.fail('预期抛出 ZeroDivisionError，但没有抛出')"""

    with pytest.raises(ZeroDivisionError) as exc:
        1 / 0

    record = make_record(exc_info=(exc.type, exc.value, exc.tb))
    payload = json.loads(JsonFormatter().format(record))

    assert 'exception' in payload
    assert 'Traceback (most recent call last)' in payload['exception']
    assert 'ZeroDivisionError' in payload['exception']


# 测试 3：extra 合并 + 保留字段跳过 + 不可序列化兜底


def test_json_formatter_merges_extra_and_skips_reserved() -> None:
    record = make_record(request_id='rid-test-merge-001', user_id='u1', obj=object())
    payload = json.loads(JsonFormatter().format(record))

    # TODO: user_id 出现在 payload
    # TODO: 'pathname' 等 LogRecord 内置字段不出现在 payload
    # TODO: payload['obj'] 是字符串（default=str 兜底）

    print(payload)

    assert 'user_id' in payload
    assert payload.get('user_id') == 'u1'

    assert all(k not in payload for k, _ in logging.LogRecord.__dict__.items())

    assert payload.get('obj') is not None
