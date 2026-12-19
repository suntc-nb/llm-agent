import pytest

from llm_app.utils.common_function import TokenCounter, TokenSlidingChatMemory


class FakeCounter(TokenCounter):
    """每个字符算一个 token，便于精确控制窗口边界。"""

    def count(self, text: str) -> int:
        return len(text)


def make_memory(
    max_total_tokens: int,
    system_prompt: str | None = None,
) -> TokenSlidingChatMemory:
    return TokenSlidingChatMemory(
        max_total_tokens=max_total_tokens, system_prompt=system_prompt, counter=FakeCounter()
    )


def test_init_without_system_prompt() -> None:
    memory = make_memory(10)
    # TODO: system_msg is None；current_total_tokens == 0
    assert memory.system_msg is None
    assert memory.current_total_tokens == 0


def test_init_with_system_prompt_counts_tokens() -> None:
    memory = make_memory(10, system_prompt='sys')
    # TODO: system_msg.token_count == 3；current_total_tokens == 3
    assert memory.system_msg is not None
    assert memory.system_msg.token_count == 3
    assert memory.current_total_tokens == 3


def test_add_message_and_get_messages() -> None:
    memory = make_memory(10, system_prompt='sys')
    memory.add_message('user', 'hello')

    history = memory.get_messages()

    # TODO: current_total_tokens == 8（3 + 5）
    # TODO: get_messages() 返回 system + user，且不含 token_count 字段
    assert memory.current_total_tokens == 8
    assert [item['role'] for item in history] == ['system', 'user']


def test_add_system_message_raises() -> None:
    memory = make_memory(10)
    # TODO: add_message('system', 'x') 抛 ValueError
    with pytest.raises(ValueError) as exc_info:
        memory.add_message('system', 'x')

    assert exc_info.type is ValueError


def test_sliding_window_evicts_oldest_when_over_limit() -> None:
    memory = make_memory(8, system_prompt='sys')
    memory.add_message('user', 'hello')  # 3 + 5 = 8，不裁剪
    memory.add_message('assistant', 'xx')  # 10 > 8，淘汰最旧的 user

    # TODO: roles == ['system', 'assistant']
    # TODO: current_total_tokens == 5

    history = memory.get_messages()

    assert [item['role'] for item in history] == ['system', 'assistant']
    assert memory.current_total_tokens == 5


def test_memory_uses_default_token_counter() -> None:
    memory = TokenSlidingChatMemory(max_total_tokens=100, system_prompt='你好')

    assert memory.system_msg is not None
    assert memory.system_msg.token_count == TokenCounter().count('你好')


def test_token_counter_empty_text() -> None:
    counter = TokenCounter()
    assert counter.count('') == 0


def test_token_counter_ascii_and_cjk() -> None:
    counter = TokenCounter(safety_factor=1.0)

    assert counter.count('hello') == 2
    assert counter.count('你好') == 2
    assert counter.count('你好hello') == 4


def test_token_counter_applies_safety_factor() -> None:
    counter = TokenCounter(safety_factor=1.1)

    # 4 个 ASCII 字符 -> 基础 1 -> ceil(1.1) = 2
    assert counter.count('abcd') == 2


def test_token_counter_count_messages() -> None:
    counter = TokenCounter(safety_factor=1.0)

    total = counter.count_messages(
        [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'hello'},
        ]
    )

    # 每条消息 overhead=4：4+ceil(3/4)=5，4+ceil(5/4)=6，总计 11
    assert total == 11


def test_memory_dict_roundtrip() -> None:
    memory = TokenSlidingChatMemory(
        max_total_tokens=100,
        system_prompt='sys',
        counter=FakeCounter(),
    )
    memory.add_message('user', 'hello')

    restored = TokenSlidingChatMemory.from_dict(
        memory.to_dict(),
        max_total_tokens=100,
        counter=FakeCounter(),
    )

    assert restored.get_messages() == memory.get_messages()
    assert restored.current_total_tokens == memory.current_total_tokens
