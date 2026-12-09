import secrets
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.security import HTTPAuthorizationCredentials
from rich.console import Console

from llm_app.core.exceptions import InvalidTokenError, MissingCredentialsError, TokenExpiredError
from llm_app.server import auth


@pytest.fixture(autouse=True)
def stable_jwt_config(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_key = secrets.token_hex(32)
    monkeypatch.setattr(
        auth,
        'jwt_config_info',
        auth.JwtConfigInfo(
            secret_key=secret_key,
            algorithm='HS256',
            token_expire_time=30,
        ),
    )


@pytest.fixture
def console() -> Console:
    return Console()


def make_credentials(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme='Bearer', credentials=token)


# 测试清单


def test_password_hash_roundtrip() -> None:
    hashed = auth.encode_pwd('secret123')
    assert hashed != 'secret123'
    assert auth.verify_pwd('secret123', hashed) is True
    assert auth.verify_pwd('wrong-password', hashed) is False
    # 同一明文两次 hash 结果不同（含随机 salt）
    assert auth.encode_pwd('secret123') != hashed


def test_create_access_token_contains_subject(console: Console) -> None:
    token = auth.create_access_token({'sub': 'user-1'})
    # TODO: 用 jwt.decode(token, 'test-secret', algorithms=['HS256']) 断言 sub 和 exp
    results = jwt.decode(
        jwt=token, key=auth.jwt_config_info.secret_key, algorithms=[auth.jwt_config_info.algorithm]
    )

    # console.print(token, results)

    assert results.get('sub') == 'user-1'
    assert results.get('exp')


def test_valid_token_returns_user_id(console) -> None:
    # TODO: token -> get_current_user -> {'user_id': 'user-1'}
    token = auth.create_access_token({'sub': 'user-2'})
    credits = make_credentials(token=token)
    results = auth.get_current_user(credentials=credits)
    # console.print(credits, results)

    assert results.get('user_id') == 'user-2'


def test_missing_credentials_raises(console: Console) -> None:
    with pytest.raises(MissingCredentialsError) as exc_info:
        auth.get_current_user(None)  # type: ignore[arg-type]
    # TODO: 断言 headers == {'WWW-Authenticate': 'Bearer'}

    # console.print(exc_info.value.__dict__)
    assert exc_info.value.headers == {'WWW-Authenticate': 'Bearer'}


def test_expired_token_raises() -> None:
    token = auth.create_access_token({'sub': 'u'}, expire_delta=timedelta(seconds=-1))
    # TODO: 断言 TokenExpiredError，并检查 headers
    with pytest.raises(TokenExpiredError) as exc_info:
        credential = make_credentials(token)
        auth.get_current_user(credential)
    assert exc_info.type is TokenExpiredError
    assert exc_info.value.headers == {'WWW-Authenticate': 'Bearer'}


def test_invalid_token_raises() -> None:
    # TODO: make_credentials('not-a-token') -> InvalidTokenError
    credential = make_credentials('fake-token')
    with pytest.raises(InvalidTokenError) as exc_info:
        auth.get_current_user(credential)
    assert exc_info.type is InvalidTokenError


def test_token_without_subject_raises(console: Console) -> None:
    token = jwt.encode(
        {'exp': datetime.now(UTC) + timedelta(minutes=5)},
        auth.jwt_config_info.secret_key,
        algorithm='HS256',
    )
    # TODO: 断言 InvalidTokenError，消息包含 '缺少用户标识'
    credential = make_credentials(token)

    with pytest.raises(InvalidTokenError) as exc_info:
        auth.get_current_user(credential)

    # console.print(exc_info.value)

    assert exc_info.type is InvalidTokenError
    assert '缺少用户标识' in exc_info.value.message
