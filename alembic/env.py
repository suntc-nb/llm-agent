import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from llm_app.core.config import DBSettings
from llm_app.core.database import Base
from llm_app.models import models  # noqa: F401

# 拿到 Alembic 的 `Config` 对象，它代表 ini 的内存视图。
config = context.config
# 查找是否有alembic.ine文件,使用这个文件的内容配置logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 从 .env 读取 DATABASE_URL；url 中的 % 需要转义，避免 configparser 插值报错
config.set_main_option(
    'sqlalchemy.url',
    DBSettings().database_url.replace('%', '%%'),  # pyright: ignore[reportCallIssue]
)
# 获取models里定义的表结构,这些表结构都映射在.metadata里
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option('sqlalchemy.url'),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix='sqlalchemy.',
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
