import re
from collections.abc import Mapping
from typing import Any, cast

MASK = '***'

# 字段名命中即整体替换
_SENSITIVE_KEY = re.compile(
    r'(?i)(password|passwd|pwd|secret|token|authorization|'
    r'api[_-]?key|access[_-]?key|private[_-]?key|cookie|credential|'
    r'phone|mobile|id[_-]?card)'
)

_BEARER = re.compile(r'(?i:(?<![a-z\-._])(?P<prefix>bearer\s+))[A-Za-z0-9\-._~+/]+=*')
_KEY_VALUE = re.compile(
    r'(?i)(?<![A-Za-z0-9])'
    r'(?P<q1>["\']?)'
    r'(?P<key>password|passwd|pwd|token|secret|api[_-]?key)'
    r'(?![A-Za-z0-9])(?P=q1)'
    r'(?P<sep>\s*[=:]\s*)'
    r'(?P<val>"[^"]*"|\'[^\']*\'|[^\s,;\]}"\']+)'
)


def _mask_key_value(m: re.Match[str]) -> str:
    val = m['val']
    quote = val[0] if val[:1] in ('"', "'") else ''
    return f'{m["q1"]}{m["key"]}{m["q1"]}{m["sep"]}{quote}{MASK}{quote}'


_PHONE = re.compile(
    r'(?<!\d)(1[3-9]\d)'
    r'\d{4}'
    r'(\d{4})(?!\d)'
)
_ID_CARD = re.compile(r'(?<!\d)\d{17}[\dXx](?!\d)')


def redact_text(text: str) -> str:
    """对自由文本做模式脱敏。

    Args:
        text: 待脱敏的原始文本。

    Returns:
        脱敏后的文本。函数幂等，重复调用结果不变。
    """
    text = _KEY_VALUE.sub(_mask_key_value, text)
    text = _BEARER.sub(rf'\g<prefix>{MASK}', text)
    text = _ID_CARD.sub(MASK, text)
    text = _PHONE.sub(r'\g<1>****\g<2>', text)
    return text


def redact_field(key: str, value: Any) -> Any:
    """按键名脱敏单个字段。

    Args:
        key: 字段名，命中敏感模式时整体替换为 MASK。
        value: 字段值，键名未命中时递归脱敏。

    Returns:
        脱敏后的值；键名命中时统一返回 MASK。
    """
    if _SENSITIVE_KEY.search(key):
        return MASK
    return redact_value(value)


def redact_value(value: Any) -> Any:
    """递归脱敏 dict / list / tuple / str。

    Args:
        value: 待脱敏的任意值。

    Returns:
        脱敏后的新对象，不修改入参。dict / list / tuple 类型保持不变。
        Mapping 子类会退化为普通 dict。

    Note:
        - 键名命中敏感模式时，值整体替换为 MASK，不再递归。
        - 不支持自引用容器（会触发 RecursionError）。
        - set / frozenset / bytes 等其他类型原样返回。
    """
    if isinstance(value, Mapping):
        # Any 经 isinstance 收窄后泛型参数为 Unknown，显式 cast 为 Any 消除 Unknown
        mapping = cast(Mapping[Any, Any], value)
        return {key: redact_field(str(key), item) for key, item in mapping.items()}
    if isinstance(value, (list, tuple)):
        # 同上：收窄后的元素类型为 Unknown，cast 为 Any 消除
        sequence = cast(list[Any] | tuple[Any, ...], value)
        items = [redact_value(item) for item in sequence]
        return tuple(items) if isinstance(sequence, tuple) else items
    if isinstance(value, str):
        return redact_text(value)
    return value
