import json
import logging
import logging.config
import sys

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import format_span_id, format_trace_id

from llm_app.core import logging as logging_module
from llm_app.core.context import reset_request_id, set_request_id
from llm_app.core.logging import (
    JsonFormatter,
    RequestIdFilter,
    SensitiveDataFilter,
    TraceContextFilter,
    setup_logging,
)
from llm_app.core.redaction import MASK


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
        _ = 1 / 0

    record = make_record(exc_info=(exc.type, exc.value, exc.tb))

    # 使用sys的Tracback
    """ try:
        1 / 0
    except ZeroDivisionError:
        record = make_record(exc_info=sys.exc_info()) """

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

    assert 'user_id' in payload
    assert payload.get('user_id') == 'u1'

    assert all(k not in payload for k, _ in logging.LogRecord.__dict__.items())

    assert payload.get('obj') is not None


# RequestIdFilter 的两条路径


def test_filter_injects_request_id_from_context() -> None:
    token = set_request_id('rid-ctx-test-001')
    try:
        record = make_record()
        assert RequestIdFilter().filter(record) is True
        assert record.request_id == 'rid-ctx-test-001'  # pyright: ignore[reportAttributeAccessIssue]
    finally:
        reset_request_id(token)


def test_filter_does_not_overwrite_explicit_request_id() -> None:
    token = set_request_id('rid-ctx-test-002')
    try:
        record = make_record(request_id='explicit')
        RequestIdFilter().filter(record)
        assert record.request_id == 'explicit'  # pyright: ignore[reportAttributeAccessIssue] # 保护兜底处理器显式传入的值
    finally:
        reset_request_id(token)


# setup_logging 的配置结构


@pytest.fixture
def captured_config(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    configs: list[dict] = []
    monkeypatch.setattr(logging.config, 'dictConfig', lambda config: configs.append(config))
    return configs


@pytest.fixture(autouse=True)
def reset_configured_flag():
    root = logging.getLogger()
    if hasattr(root, logging_module._CONFIGURED_FLAG):
        delattr(root, logging_module._CONFIGURED_FLAG)
    yield
    if hasattr(root, logging_module._CONFIGURED_FLAG):
        delattr(root, logging_module._CONFIGURED_FLAG)


# 测试 4：只有控制台


def test_setup_logging_console_only(captured_config) -> None:
    settings = logging_module.AppSettings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        log_level='DEBUG',
        log_format='text',
        log_file='',
    )
    setup_logging(settings)
    config = captured_config[0]

    assert config.get('version', '') == 1
    # 先确认 key 存在，再确认值是 False
    assert 'disable_existing_loggers' in config
    assert config['disable_existing_loggers'] is False
    assert config['root']['level'] == 'DEBUG'
    assert config['root']['handlers'] == ['console']
    assert config['handlers']['console']['formatter'] == 'text'
    assert config['handlers']['console']['filters'] == ['request_id', 'trace_context', 'sensitive']
    assert 'file' not in config['handlers']
    assert config['loggers']['uvicorn.access']['level'] == 'WARNING'
    assert '%(request_id)s' in config['formatters']['text']['format']
    assert 'trace_context' in config['filters']


# 测试 5：文件轮转 + 自动建目录


def test_setup_logging_file_handler(captured_config, tmp_path) -> None:
    log_path = tmp_path / 'nested' / 'app.log'
    settings = logging_module.AppSettings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        log_level='INFO',
        log_format='json',
        log_file=str(log_path),
        log_max_bytes=1234,
        log_backup_count=2,
    )
    setup_logging(settings)
    config = captured_config[0]
    # TODO: log_path.parent 目录已创建
    # TODO: file handler class / filename / maxBytes / backupCount / formatter='json'
    # TODO: root.handlers == ['console', 'file']

    assert log_path.parent.is_dir()
    # assert log_path.exists()
    assert config['handlers']['file']['class'] == 'logging.handlers.RotatingFileHandler'
    assert config['handlers']['file']['filename'] == str(log_path)
    assert config['handlers']['file']['maxBytes'] == 1234
    assert config['handlers']['file']['backupCount'] == 2
    assert config['handlers']['file']['formatter'] == 'json'


# 测试 6：相对路径按项目根目录解析


def test_relative_log_file_resolves_against_root(
    captured_config, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(logging_module, 'ROOT_DIR', tmp_path)
    settings = logging_module.AppSettings(_env_file=None, log_file='logs/app.log')  # pyright: ignore[reportCallIssue]
    setup_logging(settings)
    config = captured_config[0]

    # TODO: filename == str(tmp_path / 'logs' / 'app.log')
    assert config['handlers']['file']['filename'] == str(tmp_path / 'logs' / 'app.log')


def test_setup_logging_is_idempotent(captured_config) -> None:
    settings = logging_module.AppSettings(_env_file=None, log_file='')  # pyright: ignore[reportCallIssue]
    setup_logging(settings)
    setup_logging(settings)

    # TODO: len(captured_config) == 1
    assert len(captured_config) == 1


def test_sensitive_filter_redacts_message_and_extra() -> None:
    record = make_record(password='plain', user={'token': 'abc', 'name': 'Tom'})
    record.msg = 'login password=secret'
    record.args = ()

    SensitiveDataFilter().filter(record)

    # TODO: record.password == MASK
    # TODO: record.user == {'token': MASK, 'name': 'Tom'}
    # TODO: 'secret' not in record.getMessage()

    assert record.password == MASK  # pyright: ignore[reportAttributeAccessIssue]
    assert record.user == {'token': MASK, 'name': 'Tom'}  # pyright: ignore[reportAttributeAccessIssue]
    assert 'secret' not in record.getMessage()


# 测试sensitive_filter
def test_sensitive_filter_handles_percent_placeholders() -> None:
    record = make_record()
    record.msg = 'token=%s'
    record.args = ('supersecret',)

    SensitiveDataFilter().filter(record)

    # TODO: record.getMessage() == 'token=***'
    # TODO: record.args == ()

    assert record.getMessage() == 'token=***'
    assert record.args == ()


def test_sensitive_filter_redacts_exception_text() -> None:
    try:
        raise ValueError('login failed: token=supersecret')
    except ValueError:
        record = make_record(exc_info=sys.exc_info())

    SensitiveDataFilter().filter(record)

    # TODO: record.exc_text 不为空，且 'supersecret' 不在里面
    assert record.exc_text
    assert 'supersecret' not in record.exc_text


def test_setup_logging_enables_redaction_by_default(captured_config) -> None:
    settings = logging_module.AppSettings(_env_file=None, log_file='')  # pyright: ignore[reportCallIssue]
    setup_logging(settings)
    handlers = captured_config[0]['handlers']
    # TODO: console['filters'] == ['request_id', 'sensitive']

    assert handlers['console']['filters'] == ['request_id', 'trace_context', 'sensitive']


def test_setup_logging_can_disable_redaction(captured_config) -> None:
    settings = logging_module.AppSettings(_env_file=None, log_file='', log_redact=False)  # pyright: ignore[reportCallIssue]
    setup_logging(settings)
    handlers = captured_config[0]['handlers']
    # TODO: console['filters'] == ['request_id']
    # TODO: 'sensitive' 仍存在于 config['filters'] 中（只是没挂到 handler）

    assert handlers['console']['filters'] == ['request_id', 'trace_context']
    assert 'sensitive' in captured_config[0]['filters']


def test_trace_context_filter_defaults_without_span() -> None:
    """没有激活 span 时 trace_id 和 span_id 都回落为 '-'。"""
    record = make_record()

    assert TraceContextFilter().filter(record) is True
    assert record.trace_id == '-'  # pyright: ignore[reportAttributeAccessIssue]
    assert record.span_id == '-'  # pyright: ignore[reportAttributeAccessIssue]


def test_trace_context_filter_uses_active_span() -> None:
    """激活 span 时注入与 span 一致的 trace_id 和 span_id。"""
    provider = TracerProvider()
    tracer = provider.get_tracer('test')
    try:
        with tracer.start_as_current_span('demo') as span:
            record = make_record()
            TraceContextFilter().filter(record)
            ctx = span.get_span_context()

            assert record.trace_id == format_trace_id(ctx.trace_id)  # pyright: ignore[reportAttributeAccessIssue]
            assert record.span_id == format_span_id(ctx.span_id)  # pyright: ignore[reportAttributeAccessIssue]
    finally:
        provider.shutdown()


def test_trace_context_filter_does_not_overwrite_explicit_values() -> None:
    """显式传入的 trace_id / span_id 不应被过滤器覆盖。"""
    record = make_record(trace_id='explicit', span_id='explicit-span')

    TraceContextFilter().filter(record)

    assert record.trace_id == 'explicit'  # pyright: ignore[reportAttributeAccessIssue]
    assert record.span_id == 'explicit-span'  # pyright: ignore[reportAttributeAccessIssue]


def test_json_formatter_includes_trace_fields() -> None:
    """JSON 日志包含 trace_id 和 span_id，未经过 filter 时默认为 '-'。"""
    record = make_record(trace_id='a' * 32, span_id='b' * 16)
    payload = json.loads(JsonFormatter().format(record))

    assert payload['trace_id'] == 'a' * 32
    assert payload['span_id'] == 'b' * 16

    plain_record = make_record()
    plain_payload = json.loads(JsonFormatter().format(plain_record))

    assert plain_payload['trace_id'] == '-'
    assert plain_payload['span_id'] == '-'
