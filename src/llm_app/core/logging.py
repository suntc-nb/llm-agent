import json
import logging
import logging.config
from pathlib import Path
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import format_span_id, format_trace_id

from llm_app.core.config import ROOT_DIR, AppSettings
from llm_app.core.context import get_request_id
from llm_app.core.redaction import redact_field, redact_text

logger = logging.getLogger(__name__)
_CONFIGURED_FLAG = '_llm_app_logging_configured'


_STANDARD_RECORD_KEYS = frozenset(logging.LogRecord('', 0, '', 0, '', None, None).__dict__) | {
    'message',
    'asctime',
    'request_id',
}

_EXCEPTION_FORMATTER = logging.Formatter()


class SensitiveDataFilter(logging.Filter):
    """对 LogRecord 的消息、参数、extra 和异常文本做脱敏。"""

    def filter(self, record: logging.LogRecord) -> bool:
        # 1. 先得到最终消息（处理 %s 占位符），再脱敏，最后清空 args
        messages = record.getMessage()
        record.msg = redact_text(messages)
        record.args = ()

        # 2. 异常文本预先格式化并脱敏，Formatter 会优先使用 record.exc_text
        if record.exc_info and not record.exc_text:
            record.exc_text = redact_text(_EXCEPTION_FORMATTER.formatException(record.exc_info))

        # 3. 递归脱敏所有非标准字段（即 extra）
        for key, value in list(record.__dict__.items()):
            if key in _STANDARD_RECORD_KEYS or key.startswith('_'):
                continue
            record.__dict__[key] = redact_field(key, value)

        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            'timestamp': self.formatTime(record, self.datefmt),
            'level': record.levelname,
            'request_id': getattr(record, 'request_id', '-'),
            'trace_id': getattr(record, 'trace_id', '-'),
            'span_id': getattr(record, 'span_id', '-'),
            'logger': record.name,
            'message': record.getMessage(),
        }
        if record.exc_info:
            payload['exception'] = record.exc_text or self.formatException(record.exc_info)

        # 提取 extra：所有不在标准集合里的属性
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_KEYS or key.startswith('_'):
                continue
            if key in payload:  # 防止 extra 覆盖核心字段
                continue
            payload[key] = value

        return json.dumps(payload, ensure_ascii=False, default=str)


class TraceContextFilter(logging.Filter):
    """将当前 OpenTelemetry span 的 trace_id 与 span_id 注入日志记录。"""

    def filter(self, record: logging.LogRecord) -> bool:
        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            default_trace_id = format_trace_id(span_context.trace_id)
            default_span_id = format_span_id(span_context.span_id)
        else:
            default_trace_id = '-'
            default_span_id = '-'

        if not hasattr(record, 'trace_id'):
            record.trace_id = default_trace_id
        if not hasattr(record, 'span_id'):
            record.span_id = default_span_id

        return True


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, 'request_id'):
            record.request_id = get_request_id()
        return True


def setup_logging(settings: AppSettings | None = None) -> None:
    # ── 第 1 段：幂等保护 ───────────────────────────
    # 反复调用时直接返回，避免同一个 handler 被挂两次 → 日志重复两行
    root = logging.getLogger()
    if getattr(root, _CONFIGURED_FLAG, False):
        return
    # ── 第 2 段：描述"整条流水线"的字典 ─────────────
    settings = settings or AppSettings()
    log_path: Path | None = None
    if settings.log_file:
        log_path = Path(settings.log_file).expanduser()
        if not log_path.is_absolute():
            log_path = ROOT_DIR / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)  # 先建目录

    # 按开关组装 handler 的 filter 列表
    handler_filters = ['request_id', 'trace_context']

    if settings.log_redact:
        handler_filters.append('sensitive')

    # 2. 先组装 handlers，console 永远有
    handlers: dict[str, Any] = {
        'console': {
            'class': 'logging.StreamHandler',
            'level': settings.log_level,
            'formatter': settings.log_format,
            'filters': handler_filters,
            'stream': 'ext://sys.stdout',
        },
    }

    # 3. 只有配置了路径才加 file handler
    if log_path is not None:
        handlers['file'] = {
            'class': 'logging.handlers.RotatingFileHandler',
            'level': settings.log_level,
            'formatter': settings.log_format,
            'filters': handler_filters,
            'filename': str(log_path),
            'maxBytes': settings.log_max_bytes,
            'backupCount': settings.log_backup_count,
            'encoding': 'utf-8',
            'delay': True,
        }

    # 4. root 的 handler 列表跟着 handlers 走
    handler_list = list(handlers)

    # 日志配置明细
    config: dict[str, Any] = {
        'version': 1,
        'disable_existing_loggers': False,
        'formatters': {
            'text': {
                'format': '%(asctime)s|%(levelname)-8s|%(request_id)s|%(trace_id)s|%(span_id)s|%(name)s|%(message)s',
                'datefmt': '%Y-%m-%d %H:%M:%S',
            },
            'json': {'()': 'llm_app.core.logging.JsonFormatter'},
        },
        'filters': {
            'request_id': {'()': 'llm_app.core.logging.RequestIdFilter'},
            'sensitive': {'()': 'llm_app.core.logging.SensitiveDataFilter'},
            'trace_context': {'()': 'llm_app.core.logging.TraceContextFilter'},
        },
        'handlers': handlers,
        'root': {
            'level': settings.log_level,
            'handlers': handler_list,
        },
        'loggers': {
            'uvicorn': {'handlers': [], 'level': settings.log_level, 'propagate': True},
            'uvicorn.error': {'handlers': [], 'level': settings.log_level, 'propagate': True},
            'uvicorn.access': {'handlers': [], 'level': 'WARNING', 'propagate': True},
            'httpx': {'handlers': [], 'level': 'WARNING', 'propagate': True},
        },
    }
    logging.config.dictConfig(config=config)
    setattr(root, _CONFIGURED_FLAG, True)
