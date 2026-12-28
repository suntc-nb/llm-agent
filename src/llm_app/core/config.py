from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


class DBSettings(BaseSettings):
    """数据库连接配置"""

    # database_url 不设默认值。配置缺失时启动即报错，避免带着空连接串运行
    database_url: str
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / '.env',
        extra='ignore',
        env_file_encoding='utf-8',
        env_prefix='',
    )


class RedisSettings(BaseSettings):
    """Redis 连接配置。"""

    redis_url: str
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / '.env',
        extra='ignore',
        env_file_encoding='utf-8',
        env_prefix='',
    )


class AppSettings(BaseSettings):
    """应用级通用配置。

    Attributes:
        log_level: 日志级别，取值 DEBUG/INFO/WARNING/ERROR，默认 INFO。
            为 DEBUG 时开启 SQLAlchemy 的 SQL 回显（echo）。
    """

    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'] = 'INFO'
    log_format: Literal['text', 'json'] = 'text'
    log_file: str = ''
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 5
    log_redact: bool = True
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / '.env',
        extra='ignore',
        env_file_encoding='utf-8',
    )


class LLMSettings(BaseSettings):
    api_key: SecretStr
    zai_url: str
    model_name: str
    model_config = SettingsConfigDict(
        env_prefix='BIGMODEL_',
        env_file=ROOT_DIR / '.env',
        env_file_encoding='utf-8',
        extra='ignore',
    )


@lru_cache(maxsize=1)
def get_settings() -> LLMSettings:
    return LLMSettings()  # type: ignore


class AuthSettings(BaseSettings):
    secret_key: SecretStr
    algorithm: str = 'HS256'
    token_expire_time: int = 30
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / '.env',
        env_prefix='',  # 沿用现有 SECRET_KEY / ALGORITHM / TOKEN_EXPIRE_TIME
        extra='ignore',
    )


class TelemetrySettings(BaseSettings):
    """可观测性配置。"""

    otel_service_name: str = 'llm-agent'
    otel_traces_exporter: Literal['none', 'console', 'otlp'] = 'none'
    otel_exporter_otlp_endpoint: str = ''
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / '.env',
        env_prefix='',
        extra='ignore',
    )
