"""FastAPI 请求追踪中间件。"""

import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from app.shared.observability import context


def _get_client_ip(request: Request) -> str:
    if forwarded := request.headers.get("X-Forwarded-For"):
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


async def trace_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """注入并自动清理请求追踪上下文。"""
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    trace_id = request.headers.get("X-Trace-ID", request_id)
    tokens = [
        context.request_id_ctx.set(request_id),
        context.trace_id_ctx.set(trace_id),
        context.client_ip_ctx.set(_get_client_ip(request)),
        context.method_ctx.set(request.method),
        context.path_ctx.set(request.url.path),
        context.user_id_ctx.set(None),
    ]
    vars_list = [
        context.request_id_ctx,
        context.trace_id_ctx,
        context.client_ip_ctx,
        context.method_ctx,
        context.path_ctx,
        context.user_id_ctx,
    ]
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = trace_id
        return response
    finally:
        for var, token in reversed(list(zip(vars_list, tokens, strict=True))):
            var.reset(token)
