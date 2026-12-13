from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from pydantic import BaseModel, Field

from llm_app.core.config import AuthSettings
from llm_app.core.exceptions import InvalidTokenError, MissingCredentialsError, TokenExpiredError


class JwtConfigInfo(BaseModel):
    secret_key: str = Field(description='加密密钥')
    algorithm: str = Field(description='加密算法')
    token_expire_time: int = Field(description='令牌有效时间,单位:分钟')


class UserInfo(BaseModel):
    user_id: str = Field(description='用户id')


auth_settings = AuthSettings()  # type: ignore[call-arg]  # 由 pydantic-settings 从环境变量/.env 注入

jwt_config_info = JwtConfigInfo(
    secret_key=auth_settings.secret_key.get_secret_value(),
    algorithm=auth_settings.algorithm,
    token_expire_time=auth_settings.token_expire_time,
)

pwd_context = PasswordHash.recommended()


def encode_pwd(password: str) -> str:
    """密码hash加密

    Args:
        password (str): 用户的明文密码

    Returns:
        str: 加密后的密文
    """
    return pwd_context.hash(password)


def verify_pwd(plain_pwd: str, hashed_pwd: str) -> bool:
    """验证用户密码

    Args:
        plain_pwd (str): 明文密码
        hashed_pwd (str): 密文密码

    Returns:
        bool: 登录结果,true or false
    """
    return pwd_context.verify(plain_pwd, hashed_pwd)


def create_access_token(userinfo: dict, expire_delta: timedelta | None = None) -> str:
    encode_content = userinfo.copy()
    expire_time = datetime.now(UTC) + (
        expire_delta or timedelta(minutes=jwt_config_info.token_expire_time)
    )
    encode_content.update({'exp': expire_time})
    return jwt.encode(
        payload=encode_content, key=jwt_config_info.secret_key, algorithm=jwt_config_info.algorithm
    )


security = HTTPBearer(auto_error=False)

WWW_AUTH_HEADERS = {'WWW-Authenticate': 'Bearer'}


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> dict:
    if credentials is None:
        raise MissingCredentialsError(headers=WWW_AUTH_HEADERS)
    try:
        payload = jwt.decode(
            credentials.credentials,
            jwt_config_info.secret_key,
            algorithms=[jwt_config_info.algorithm],
        )

    except jwt.ExpiredSignatureError as err:
        raise TokenExpiredError(headers=WWW_AUTH_HEADERS) from err
    except jwt.InvalidTokenError as err:
        raise InvalidTokenError(headers=WWW_AUTH_HEADERS) from err
    user_id = payload.get('sub')
    if not isinstance(user_id, str) or not user_id:
        raise InvalidTokenError('Token 缺少用户标识', headers=WWW_AUTH_HEADERS)
    return {'user_id': user_id}
