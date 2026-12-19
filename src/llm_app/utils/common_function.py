import logging
import math
from collections import deque
from typing import Any, Literal, Self

from pydantic import BaseModel, Field

# TOKENIZER_NAME = 'BAAI/bge-m3'
# tokenizer = AutoTokenizer.from_pretrained(TOKENIZER_NAME)

__all__ = ['TokenCounter', 'TokenSlidingChatMemory']

logger = logging.getLogger(__name__)

DEFAULT_CHARS_PER_TOKEN = 4
DEFAULT_MESSAGE_OVERHEAD = 4
DEFAULT_SAFETY_FACTOR = 1.1


def _is_cjk(ch: str) -> bool:
    """判断字符是否属于中日韩文字范围。"""
    code = ord(ch)
    return (
        0x3400 <= code <= 0x4DBF  # CJK 扩展 A
        or 0x4E00 <= code <= 0x9FFF  # CJK 统一表意文字
        or 0x3040 <= code <= 0x30FF  # 平假名、片假名
        or 0xAC00 <= code <= 0xD7AF  # 韩文音节
        or 0xF900 <= code <= 0xFAFF  # CJK 兼容表意文字
    )


class TokenCounter:
    """启发式 token 估算器，不依赖具体模型分词器。"""

    def __init__(
        self,
        chars_per_token: int = DEFAULT_CHARS_PER_TOKEN,
        message_overhead: int = DEFAULT_MESSAGE_OVERHEAD,
        safety_factor: float = DEFAULT_SAFETY_FACTOR,
    ) -> None:
        self.chars_per_token = chars_per_token
        self.message_overhead = message_overhead
        self.safety_factor = safety_factor

    def count(self, text: str) -> int:
        """估算单段文本的 token 数。

        Args:
            text: 待估算文本。

        Returns:
            int: 估算的 token 数，空文本返回 0。
        """
        if not text:
            return 0
        cjk_chars = sum(1 for ch in text if _is_cjk(ch))
        other_chars = len(text) - cjk_chars
        base = cjk_chars + math.ceil(other_chars / self.chars_per_token)
        return math.ceil(base * self.safety_factor)

    def count_messages(self, messages: list[dict[str, str]]) -> int:
        """估算一组聊天消息的总 token 数。

        Args:
            messages: 消息列表，每项至少包含 content 字段。

        Returns:
            int: 包含每条消息固定开销的总估算值。
        """
        return sum(
            self.message_overhead + self.count(message.get('content', '')) for message in messages
        )


class MessageItem(BaseModel):
    role: Literal['system', 'user', 'assistant', 'tool', 'function'] = Field(
        description='消息角色类型'
    )
    content: str = Field(description='消息内容')
    token_count: int = Field(description='当前信息的token数量')


class TokenSlidingChatMemory:
    def __init__(
        self,
        max_total_tokens: int,
        system_prompt: str | None = None,
        counter: TokenCounter | None = None,
    ) -> None:
        self.max_total_tokens = max_total_tokens
        self.counter = counter if counter is not None else TokenCounter()

        # 系统提示词，永久保留，不参与滑动淘汰
        self.system_msg: MessageItem | None = None
        if system_prompt is not None:
            sys_token = self.counter.count(system_prompt)
            self.system_msg = MessageItem(
                role='system', content=system_prompt, token_count=sys_token
            )

        # deque 存放 user / assistant 对话历史，滑动窗口主体
        self.history: deque[MessageItem] = deque()

    def _count_text_token(self, text: str) -> int:
        """计算一段文本的token数量"""
        return self.counter.count(text)

    @property
    def current_total_tokens(self) -> int:
        """当前全部上下文总token（系统词+历史消息）"""
        total = self.system_msg.token_count if self.system_msg else 0
        for item in self.history:
            total += item.token_count
        return total

    def add_message(self, role: str, content: str) -> None:
        """新增对话消息，自动触发滑动裁剪，淘汰最旧消息"""
        if role == 'system':
            raise ValueError('系统提示词请在初始化时设置，不支持add_message添加system')

        msg_token = self._count_text_token(content)
        new_item = MessageItem(role=role, content=content, token_count=msg_token)  # type: ignore
        self.history.append(new_item)

        # 滑动窗口裁剪：总token超标，持续弹出最左侧（最早）消息
        while self.current_total_tokens > self.max_total_tokens and len(self.history) > 0:
            removed = self.history.popleft()
            logger.debug(
                '窗口裁剪: 丢弃历史消息 role=%s token=%s',
                removed.role,
                removed.token_count,
            )

    def get_messages(self) -> list[dict[str, str]]:
        """输出可直接传给OpenAI ChatCompletion的messages列表"""
        out = []
        if self.system_msg:
            out.append(self.system_msg.model_dump(include={'role', 'content'}))
        for item in self.history:
            out.append(item.model_dump(include={'role', 'content'}))
        return out

    def clear_history(self) -> None:
        """清空对话历史，保留系统提示词"""
        self.history.clear()

    def to_dict(self) -> dict[str, Any]:
        """导出可 JSON 序列化的会话状态。

        Returns:
            dict[str, Any]: 包含 system 和 history 的字典。
        """
        return {
            'system': self.system_msg.model_dump() if self.system_msg is not None else None,
            'history': [item.model_dump() for item in self.history],
        }

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        max_total_tokens: int,
        counter: TokenCounter | None = None,
    ) -> Self:
        """从字典恢复会话记忆。

        Args:
            data: to_dict() 生成的字典。
            max_total_tokens: 滑动窗口预算。
            counter: 可选的自定义计数器。

        Returns:
            TokenSlidingChatMemory: 恢复后的会话记忆。
        """
        memory = cls(max_total_tokens=max_total_tokens, counter=counter)
        system = data.get('system')
        if isinstance(system, dict):
            memory.system_msg = MessageItem.model_validate(system)

        history = data.get('history')
        if isinstance(history, list):
            for item in history:
                memory.history.append(MessageItem.model_validate(item))

        return memory
