from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import exists, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from llm_app.core.config import get_settings
from llm_app.core.context import get_request_id
from llm_app.core.database import SessionLocal, engine, get_db
from llm_app.core.exceptions import (
    AppError,
    ExternalServiceError,
    InvalidCredentialsError,
    SessionNotFoundError,
    UserAlreadyExistsError,
)
from llm_app.core.logging import setup_logging
from llm_app.core.metrics import METRICS, render_metrics
from llm_app.core.redis import create_redis_client
from llm_app.core.tracing import setup_tracing
from llm_app.models import models
from llm_app.schemas import schemas
from llm_app.server.auth import create_access_token, encode_pwd, get_current_user, verify_pwd
from llm_app.server.dependencies import get_http_client, get_redis, get_session_store
from llm_app.server.exception_handlers import (
    app_error_handler,
    http_exception_handler,
    sqlalchemy_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from llm_app.server.metrics_middleware import MetricsMiddleware
from llm_app.server.middleware import RequestContextMiddleware
from llm_app.utils.common_class import CommonLlmApi
from llm_app.utils.common_function import TokenSlidingChatMemory
from llm_app.utils.session_memory import SESSION_MAX_TOTAL_TOKENS, SessionMemoryStore
from llm_app.utils.sse import encode_event, extract_content, parse_data_line

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """管理应用级共享资源：共享 HTTP 客户端。

    AsyncClient 内部的连接池和异步原语会绑定到创建它的事件循环，
    因此必须在 lifespan 内创建/关闭，不能放在模块顶层。

    Args:
        app: FastAPI 应用实例，共享资源挂载到 app.state。

    Yields:
        None: 应用运行期间的控制权。
    """
    # 日志入口
    setup_logging()
    # 超时按用途拆开：建连要快速失败，流式读取要允许模型长时间思考。
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0),
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        # 流式场景关闭压缩协商，避免压缩缓冲吞掉增量内容
        headers={'Accept-Encoding': 'identity'},
    )

    app.state.redis = create_redis_client()
    app.state.session_store = SessionMemoryStore(app.state.redis)
    try:
        await app.state.redis.ping()
        yield
    finally:
        # 在同一个事件循环内关闭，释放连接池中的 keep-alive 连接
        await app.state.redis.aclose()
        await app.state.http_client.aclose()
        await engine.dispose()
        if app.state.tracer_provider is not None:
            app.state.tracer_provider.shutdown()


app = FastAPI(title='LLM Chat Server', lifespan=lifespan, docs_url=None)
# 注册中间件,处理logger
app.add_middleware(RequestContextMiddleware)
# 注册中间件,处理metrics上报指标
app.add_middleware(MetricsMiddleware)
# 注册tracer和instrumentor
tracer_provider = setup_tracing()
app.state.tracer_provider = tracer_provider

if tracer_provider is not None:
    # 添加app埋点
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=tracer_provider,
        excluded_urls='/metrics,/api/health,/api/health/ready',
        exclude_spans=['send', 'receive'],
    )
    # 添加httpx客户端埋点
    HTTPXClientInstrumentor().instrument(tracer_provider=tracer_provider)
    # 添加SQLAlchemy埋点
    SQLAlchemyInstrumentor().instrument(tracer_provider=tracer_provider, engine=engine.sync_engine)
    # 添加Redis埋点
    RedisInstrumentor().instrument(tracer_provider=tracer_provider)
# 注册异常处理handlers
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(SQLAlchemyError, sqlalchemy_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

# 挂载静态页面
static_dir = Path(__file__).parent.parent / 'static'
app.mount('/static', StaticFiles(directory=str(static_dir), html=True), name='static')


@app.get('/docs', include_in_schema=False)
def custom_swagger_ui() -> HTMLResponse:
    """使用本地静态资源渲染 Swagger UI。

    默认页面依赖 jsdelivr CDN，国内网络常无法访问导致白屏。
    这里改为加载 ``static/swagger`` 下的本地文件，完全离线可用。

    Returns:
        HTMLResponse: Swagger UI 页面。
    """
    return get_swagger_ui_html(
        openapi_url=app.openapi_url or '/openapi.json',
        title=f'{app.title} - Swagger UI',
        swagger_js_url='/static/swagger/swagger-ui-bundle.js',
        swagger_css_url='/static/swagger/swagger-ui.css',
    )


@app.get('/metrics', include_in_schema=False)
def metrics() -> Response:
    return Response(content=render_metrics(), media_type=CONTENT_TYPE_LATEST)


class LoginInfo(BaseModel):
    user_id: str
    user_name: str
    token: str


# 用户数据表映射,
user_map_id: dict[str, LoginInfo] = {}


# 常量定义
READINESS_TIMEOUT_SECONDS = 2.0


async def _check_database(
    db: AsyncSession,
    *,
    timeout: float = READINESS_TIMEOUT_SECONDS,
) -> bool:
    """执行 SELECT 1 检查数据库可用性，失败返回 False。

    Args:
        db (AsyncSession): 全局的数据库连接会话

    Raises:
        SQLAlchemyError: SQLAlchemy 框架抛出的异常（ORM、Core、连接池、驱动包装异常）
        OSError: 系统错误
        TimeoutError: 超时错误

    Returns:
        bool: 数据库可用性结果

    """
    try:
        await asyncio.wait_for(
            db.execute(text('SELECT 1')),
            timeout=timeout,
        )
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.warning(
            '数据库就绪检查失败:%s',
            type(exc).__name__,
        )
        return False
    return True


async def _check_redis(
    redis: Redis,
    *,
    timeout: float = READINESS_TIMEOUT_SECONDS,
) -> bool:
    """执行 PING 检查 Redis 可用性。

    Args:
        redis (Redis): Redis 异步客户端。
        timeout (float): 单次检查超时时间，单位为秒。

    Returns:
        bool: Redis 可用时为 True，否则为 False。
    """
    try:
        await asyncio.wait_for(
            redis.ping(),
            timeout=timeout,
        )
    except (RedisError, OSError, TimeoutError) as exc:
        logger.warning('Redis 就绪检查失败:%s', type(exc).__name__)
        return False
    return True


@app.get('/api/health')
def health_check() -> dict:
    """服务健康检查。

    Returns:
        dict: 服务状态与当前时间。
    """
    return {
        'status': 'ok',
        'message': 'server is running!',
        'now': datetime.now(UTC).isoformat(),
    }


@app.get('/api/health/ready', include_in_schema=False)
async def readiness_check(
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> JSONResponse:
    db_ok, redis_ok = await asyncio.gather(_check_database(db), _check_redis(redis))

    checks = {
        'database': 'ok' if db_ok else 'unavailable',
        'redis': 'ok' if redis_ok else 'unavailable',
    }

    ready = db_ok and redis_ok

    if not ready:
        logger.warning(
            '就绪检查未通过:%s',
            checks,
            extra={'error_code': 'READINESS_CHECK_FAILED', 'checks': checks},
        )
    return JSONResponse(
        status_code=200 if ready else 503,
        content={
            'status': 'ok' if ready else 'unavailable',
            'checks': checks,
            'now': datetime.now(UTC).isoformat(),
        },
    )


@app.get('/api/debug/users')
def debug_users(current_user: Annotated[dict, Depends(get_current_user)]):
    """测试token有效性"""
    # user = user_map_id.get(current_user['user_id'])
    return {'message': 'test is ok!'}


@app.post('/api/auth/register')
async def register(userinfo: schemas.UserInfo, db: Annotated[AsyncSession, Depends(get_db)]):
    stmt = select(exists().where(models.UserInfo.user_name == userinfo.username))
    if await db.scalar(stmt):
        raise UserAlreadyExistsError()
    hash_pwd = await asyncio.to_thread(encode_pwd, userinfo.password)
    newuser = models.UserInfo(user_name=userinfo.username, user_hashed_pwd=hash_pwd)
    db.add(newuser)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if 'user_name' in str(exc.orig):
            raise UserAlreadyExistsError() from exc
        raise
    await db.refresh(newuser)
    return {'message': '用户注册成功'}


@app.post('/api/auth/login')
async def login(
    userinfo: schemas.LoginRegister, db: Annotated[AsyncSession, Depends(get_db)]
) -> schemas.LoginResponse:
    """用户登录验证
    Args:
        reg_info (RegisterInfo): 登录请求信息对象
    Raises:
        HTTPException: 错误信息
    Returns:
        LoginResponse: 登录响应（包含access_token、用户ID、用户名）
    """
    stmt = select(models.UserInfo).where(models.UserInfo.user_name == userinfo.username)
    res_user = await db.scalar(stmt)

    if not res_user or not await asyncio.to_thread(
        verify_pwd,
        userinfo.password,
        hashed_pwd=res_user.user_hashed_pwd,
    ):
        raise InvalidCredentialsError(headers={'WWW-Authenticate': 'Bearer'})

    access_token = create_access_token(userinfo={'sub': res_user.user_id})
    # user.access_token = access_token
    user_logininfo = user_map_id.get(res_user.user_id)
    if user_logininfo:
        user_logininfo.token = access_token
    else:
        user_map_id.update(
            {
                res_user.user_id: LoginInfo(
                    user_id=res_user.user_id, user_name=userinfo.username, token=access_token
                )
            }
        )
    return schemas.LoginResponse(
        user_id=res_user.user_id,
        username=res_user.user_name,
        token=access_token,
    )


@app.post('/api/session')
async def creat_session(
    session_data: schemas.SessionCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[dict, Depends(get_current_user)],
) -> schemas.SessionResponse | None:
    new_session = models.ChatSession(
        user_id=current_user['user_id'], session_name=session_data.session_name
    )
    db.add(new_session)
    await db.commit()
    await db.refresh(new_session)
    return schemas.SessionResponse(
        session_id=new_session.session_id,
        session_name=new_session.session_name,
        user_id=new_session.user_id,
        created_at=new_session.created_at,
    )


@app.get('/api/sessions')
async def list_sessions(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[dict, Depends(get_current_user)],
) -> list[schemas.SessionResponse]:
    stmt = select(models.ChatSession).where(models.ChatSession.user_id == current_user['user_id'])
    sessions = (await db.scalars(stmt)).all()

    return [schemas.SessionResponse.model_validate(s) for s in sessions]


async def _delete_session_memory(store: SessionMemoryStore, session_id: str) -> None:
    """尽力删除 Redis 中的会话记忆，失败只记录日志。

    Args:
        store: 会话记忆存储。
        session_id: 会话 ID。
    """
    try:
        await store.delete(session_id)
    except RedisError as exc:
        logger.warning(
            '删除会话记忆失败, session_id=%s',
            session_id,
            exc_info=exc,
            extra={
                'error_code': 'SESSION_MEMORY_DELETE_FAILED',
                'session_id': session_id,
            },
        )


@app.delete('/api/sessions/{session_id}')
async def delete_session(
    session_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[dict, Depends(get_current_user)],
    store: Annotated[SessionMemoryStore, Depends(get_session_store)],
) -> dict:
    stmt = select(models.ChatSession).where(
        models.ChatSession.user_id == current_user['user_id'],
        models.ChatSession.session_id == session_id,
    )
    session = await db.scalar(stmt)
    if not session:
        raise SessionNotFoundError()
    # commit 后实例会过期，删除前先取出名称，避免 ObjectDeletedError
    session_name = session.session_name

    # chat_messages 外键已配置 ON DELETE CASCADE，子表消息由数据库级联删除
    await db.delete(session)
    await db.commit()

    await _delete_session_memory(store, session_id)
    return {
        'code': 0,
        'message': f'用户：{current_user["user_id"]}的会话：{session_name}已删除',
    }


async def _load_memory(
    session_id: str,
    db: AsyncSession,
    store: SessionMemoryStore,
) -> TokenSlidingChatMemory:
    """获取会话记忆；Redis 未命中时从数据库历史重建。

    Args:
        session_id: 会话 ID。
        db: 异步数据库会话。
        store: Redis 会话记忆存储。

    Returns:
        TokenSlidingChatMemory: 该会话的内存对象。
    """
    memory = await store.load(session_id)
    if memory is not None:
        METRICS.session_memory_cache.labels(result='hit').inc()  # 命中缓存
        return memory

    async with store.lock(session_id):
        # 双重检查：等待锁期间可能已被其他请求创建
        memory = await store.load(session_id)
        if memory is not None:
            METRICS.session_memory_cache.labels(result='hit').inc()  # 命中缓存
            return memory

        stmt = (
            select(models.ChatMessage)
            .where(models.ChatMessage.session_id == session_id)
            .order_by(models.ChatMessage.created_at)
        )
        memory = TokenSlidingChatMemory(max_total_tokens=SESSION_MAX_TOTAL_TOKENS)
        result = await db.scalars(stmt)
        for msg in result.all():
            memory.add_message(role=msg.role, content=msg.content)
        METRICS.session_memory_cache.labels(result='miss').inc()  # 未命中缓存
        await store.save(session_id, memory)
    return memory


async def _save_assistant_message(
    session_id: str,
    content: str,
) -> bool:
    """持久化 assistant 消息，失败时记录日志并返回 False。"""
    try:
        async with SessionLocal() as db:
            db.add(models.ChatMessage(session_id=session_id, role='assistant', content=content))
            await db.commit()

        return True
    except SQLAlchemyError as exc:
        # db.rollback()
        logger.error(
            '保存 assistant 消息失败, session_id=%s',
            session_id,
            exc_info=exc,
            extra={
                'error_code': 'ASSISTANT_MESSAGE_SAVE_FAILED',
                'exception_type': type(exc).__name__,
                'session_id': session_id,
            },
        )
        return False


async def _persist_assistant_message(
    session_id: str,
    assistant_content: str,
    memory: TokenSlidingChatMemory,
    store: SessionMemoryStore,
) -> None:
    """持久化 assistant 消息并更新会话记忆。

    Args:
        session_id: 会话 ID。
        assistant_content: 本轮 assistant 完整回复内容。
        memory: 会话记忆。
        store: Redis 会话记忆存储。
    """
    save_status = await _save_assistant_message(session_id, assistant_content)
    if not save_status:
        return

    memory.add_message(role='assistant', content=assistant_content)
    try:
        await store.save(session_id, memory)
    except RedisError as exc:
        logger.warning(
            '保存会话记忆到 Redis 失败, session_id=%s',
            session_id,
            exc_info=exc,
            extra={
                'request_id': get_request_id(),
                'error_code': 'SESSION_MEMORY_SAVE_FAILED',
                'session_id': session_id,
            },
        )


async def chat_stream_generator(
    client: httpx.AsyncClient,
    session_id: str,
    memory: TokenSlidingChatMemory,
    store: SessionMemoryStore,
) -> AsyncGenerator[str, None]:
    """流式返回 LLM 回复，并在结束时持久化。

    Args:
        client: 共享 HTTP 客户端。
        session_id: 会话 ID。
        memory: 会话记忆。
        store: Redis 会话记忆存储。

    Yields:
        str: SSE 格式的事件数据。
    """
    stream_start = time.perf_counter()
    outcome = 'error'
    first_token_recorded = False

    llm = CommonLlmApi(get_settings(), temperature=0.7, top_p=0.9)

    assistant_content = ''
    try:
        async for line in llm.astream_chat(client, memory.get_messages()):
            data_str = parse_data_line(line) if line else None
            if data_str is None:
                continue
            if data_str == '[DONE]':
                break
            try:
                content_chunk = extract_content(data_str)
            except json.JSONDecodeError:
                continue
            if content_chunk:
                if not first_token_recorded:
                    METRICS.llm_first_token.observe(time.perf_counter() - stream_start)
                    first_token_recorded = True
                assistant_content += content_chunk
                yield encode_event('token', {'content': content_chunk})
        outcome = 'success'
    except ExternalServiceError as exc:
        request_id = get_request_id()
        upstream_status = (exc.details or {}).get('upstream_status', '')
        upstream_body = (exc.internal_details or {}).get('upstream_body', '')
        logger.error(
            'LLM 流式对话失败, session_id=%s, upstream_status=%s, upstream_body=%s',
            session_id,
            upstream_status,
            upstream_body,
            exc_info=exc,
            extra={
                'request_id': request_id,
                'error_code': 'LLM_STREAM_FAILED',
                'exception_type': type(exc).__name__,
                'session_id': session_id,
                'upstream_status': upstream_status,
                'upstream_body': upstream_body,
            },
        )
        # 响应头已经发出，全局处理器无法再改状态码，只能用 SSE 事件通知客户端

        yield encode_event(
            'app_err',
            {
                'error': 'LLM 服务暂时不可用，请稍后重试',
                'request_id': request_id,
            },
        )
    finally:
        METRICS.llm_stream_duration.labels(outcome=outcome).observe(
            time.perf_counter() - stream_start
        )
        METRICS.chat_streams.labels(outcome=outcome).inc()
        if assistant_content:
            await _persist_assistant_message(session_id, assistant_content, memory, store)

    yield encode_event('done', {})


@app.post('/api/chat/stream')
async def chat_stream(
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    chat_request: schemas.ChatRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[dict, Depends(get_current_user)],
    store: Annotated[SessionMemoryStore, Depends(get_session_store)],
):
    stmt = select(models.ChatSession).where(
        models.ChatSession.session_id == chat_request.session_id,
        models.ChatSession.user_id == current_user['user_id'],
    )
    session = await db.scalar(stmt)
    if not session:
        raise SessionNotFoundError()

    # 阶段一,数据库操作走全局处理器,返回标准的JSON错误
    memory = await _load_memory(chat_request.session_id, db, store)
    memory.add_message(role='user', content=chat_request.content)
    db.add(
        models.ChatMessage(
            session_id=chat_request.session_id, role='user', content=chat_request.content
        )
    )
    try:
        await db.commit()
    except SQLAlchemyError:
        await _delete_session_memory(store, chat_request.session_id)
        raise
    try:
        await store.save(chat_request.session_id, memory)
    except RedisError:
        await _delete_session_memory(store, chat_request.session_id)
        raise

    # 阶段二,只做流式响应
    return StreamingResponse(
        chat_stream_generator(
            client=client,
            session_id=chat_request.session_id,
            memory=memory,
            store=store,
        ),
        media_type='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no',
        },
    )


@app.get('/api/sessions/{session_id}/messages')
async def list_messages(
    session_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[dict, Depends(get_current_user)],
) -> list[schemas.ChatMessageResponse]:
    stmt = select(
        exists().where(
            models.ChatSession.session_id == session_id,
            models.ChatSession.user_id == current_user['user_id'],
        )
    )
    if not await db.scalar(stmt):
        raise SessionNotFoundError('会话不存在或无权访问')

    stmt = (
        select(models.ChatMessage)
        .where(models.ChatMessage.session_id == session_id)
        .order_by(models.ChatMessage.created_at)
    )
    return [schemas.ChatMessageResponse.model_validate(m) for m in (await db.scalars(stmt)).all()]
