import pytest
from rich.console import Console

from llm_app.core.redaction import MASK, redact_text, redact_value


@pytest.fixture
def console() -> Console:
    return Console()


def test_redact_sensitive_keys_recursively(console: Console) -> None:
    raw_data = {
        'Authorization': 'Bearer 7c6415f256ffd3ec851441918b2e49d2',
        'password': '123',
        'PhoneNo': '13723456789',
        'id': '420621190002242825',
        'user': {'token': '7c6415f256223ec851sdf441918bsf2e49d4', 'name': 'Tom'},
        'items': [{'api_key': 'secrets'}],
    }

    data = redact_value(raw_data)
    # console.print(data)

    assert data.get('Authorization') == MASK
    assert data.get('password') == MASK
    assert data.get('user').get('token') == MASK
    assert data['user']['name'] == 'Tom'


def test_redact_text_masks_bearer_token() -> None:
    # TODO: 'Authorization: Bearer abc.def' 里不再出现 abc.def
    redacted = redact_text('Authorization: Bearer abc.def')

    assert 'abc.def' not in redacted


def test_redact_text_masks_key_value() -> None:
    # TODO: 'password=secret' -> 'password=***'
    redacted = redact_text('password=secret')

    assert redacted == 'password=***'


def test_redact_text_masks_phone_and_id_card() -> None:
    # TODO: '13812345678' 和 '110101199001011234' 被遮住
    redacted = redact_text('PHONENO=13812345678,ID=110101199001011234')

    assert redacted == 'PHONENO=138****5678,ID=***'


def test_non_sensitive_values_unchanged() -> None:
    # TODO: user_id、session_id、普通文本保持原样
    redacted = redact_text('user_id=u345678,session_id=s110111234')

    assert redacted == 'user_id=u345678,session_id=s110111234'
