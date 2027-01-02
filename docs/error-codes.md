# 错误码目录

## 统一错误响应

所有 HTTP 错误返回同一结构：

```json
{
  "code": "SESSION_NOT_FOUND",
  "message": "会话不存在",
  "request_id": "req-123",
  "timestamp": "2026-12-13T10:00:00+00:00",
  "details": {}
}
```

- `details` 是可公开的补充信息，可能不存在。
- `internal_details` 只写入日志，绝不返回客户端。
- 响应头始终包含 `X-Request-ID`。

## 业务错误码

| code | HTTP | 异常类 | 日志级别 |
|---|---|---|---|
| `BAD_REQUEST` | 400 | `BadRequestError` | WARNING |
| `UNAUTHORIZED` | 401 | `AuthenticationError` | WARNING |
| `FORBIDDEN` | 403 | `PermissionDeniedError` | WARNING |
| `NOT_FOUND` | 404 | `NotFoundError` | WARNING |
| `CONFLICT` | 409 | `ConflictError` | WARNING |
| `UPSTREAM_ERROR` | 502 | `ExternalServiceError` | ERROR |
| `SESSION_NOT_FOUND` | 404 | `SessionNotFoundError` | WARNING |
| `USER_ALREADY_EXISTS` | 409 | `UserAlreadyExistsError` | WARNING |
| `INVALID_CREDENTIALS` | 401 | `InvalidCredentialsError` | WARNING |
| `MISSING_CREDENTIALS` | 401 | `MissingCredentialsError` | WARNING |
| `INVALID_TOKEN` | 401 | `InvalidTokenError` | WARNING |
| `TOKEN_EXPIRED` | 401 | `TokenExpiredError` | WARNING |
| `READINESS_CHECK_FAILED` | WARNING | 就绪检查中数据库或 Redis 不可用 |

## 框架与基础设施错误码

| code | HTTP | 来源 | 日志级别 |
|---|---|---|---|
| `VALIDATION_ERROR` | 422 | 请求参数校验失败 | WARNING |
| `HTTP_<status>` | 原始状态码 | Starlette / FastAPI `HTTPException` | 4xx WARNING / 5xx ERROR |
| `DATABASE_ERROR` | 500 | `SQLAlchemyError` | ERROR |
| `INTERNAL_ERROR` | 500 | 未捕获异常 | ERROR |

## SSE 事件

流式接口在响应头发出后无法再修改 HTTP 状态码，使用事件表达结果：

| event | data | 含义 |
|---|---|---|
| `token` | `{"content": "..."}` | 增量文本 |
| `app_err` | `{"error": "...", "request_id": "..."}` | 流式过程中发生错误 |
| `done` | `{}` | 本轮回答结束 |

## 仅写入日志的 error_code

| code | 含义 |
|---|---|
| `LLM_STREAM_FAILED` | 上游 LLM 流式调用失败 |
| `ASSISTANT_MESSAGE_SAVE_FAILED` | assistant 消息落库失败 |
| `SESSION_MEMORY_SAVE_FAILED` | 会话记忆写入 Redis 失败 |
| `SESSION_MEMORY_DELETE_FAILED` | 会话记忆从 Redis 删除失败 |

## 约定

- 4xx 使用 WARNING，不打印堆栈。
- 5xx 使用 ERROR，打印堆栈。
- 具体异常类型通过日志字段 `exception_type` 记录。
- 新增业务错误时，继承 `AppError` 并定义 `code`、`http_status`、`log_level`、`default_message`。
