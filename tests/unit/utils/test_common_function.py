import pytest

from llm_app.utils import common_function
from llm_app.utils.common_function import TokenSlidingChatMemory


class FakeTokenizer:
    """每个字符算一个 token，便于精确控制窗口边界。"""

    def encode(self, text: str, add_special_tokens: bool = True) -> list[int]:
        return list(range(len(text)))


@pytest.fixture(autouse=True)
def fake_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        common_function,
        '_load_tokenizer',
        lambda model_name: FakeTokenizer(),
    )


def test_init_without_system_prompt() -> None:
    memory = TokenSlidingChatMemory(max_total_tokens=10)
    # TODO: system_msg is None；current_total_tokens == 0
    assert memory.system_msg is None
    assert memory.current_total_tokens == 0


def test_init_with_system_prompt_counts_tokens() -> None:
    memory = TokenSlidingChatMemory(max_total_tokens=10, system_prompt='sys')
    # TODO: system_msg.token_count == 3；current_total_tokens == 3
    assert memory.system_msg is not None
    assert memory.system_msg.token_count == 3
    assert memory.current_total_tokens == 3


def test_add_message_and_get_messages() -> None:
    memory = TokenSlidingChatMemory(max_total_tokens=10, system_prompt='sys')
    memory.add_message('user', 'hello')

    history = memory.get_messages()

    # TODO: current_total_tokens == 8（3 + 5）
    # TODO: get_messages() 返回 system + user，且不含 token_count 字段
    assert memory.current_total_tokens == 8
    assert [item['role'] for item in history] == ['system', 'user']


def test_add_system_message_raises() -> None:
    memory = TokenSlidingChatMemory(max_total_tokens=10)
    # TODO: add_message('system', 'x') 抛 ValueError
    with pytest.raises(ValueError) as exc_info:
        memory.add_message('system', 'x')

    assert exc_info.type is ValueError


def test_sliding_window_evicts_oldest_when_over_limit() -> None:
    memory = TokenSlidingChatMemory(max_total_tokens=8, system_prompt='sys')
    memory.add_message('user', 'hello')  # 3 + 5 = 8，不裁剪
    memory.add_message('assistant', 'xx')  # 10 > 8，淘汰最旧的 user

    # TODO: roles == ['system', 'assistant']
    # TODO: current_total_tokens == 5

    history = memory.get_messages()

    assert [item['role'] for item in history] == ['system', 'assistant']
    assert memory.current_total_tokens == 5
