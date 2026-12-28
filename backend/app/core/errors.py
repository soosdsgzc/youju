from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("qinghe")


class AppError(Exception):
    """业务错误：对外只暴露统一错误结构，不暴露堆栈与上游原文。"""

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=error_body(exc.code, exc.message))

    @app.exception_handler(RequestValidationError)
    async def _handle_request_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith(("/api/auth/", "/api/admin/")):
            return JSONResponse(status_code=400, content=error_body("VALIDATION_ERROR", "请检查账号资料和输入格式。"))
        errors = exc.errors()
        if errors:
            first = errors[0]
            loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
            where = f"（{loc}）" if loc else ""
            msg = f"请求参数不合法{where}：{first.get('msg', '校验失败')}"
        else:
            msg = "请求参数不合法。"
        return JSONResponse(status_code=400, content=error_body("VALIDATION_ERROR", msg))

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_map = {
            400: "BAD_REQUEST",
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
            413: "PAYLOAD_TOO_LARGE",
        }
        detail = exc.detail if isinstance(exc.detail, str) else ""
        if not detail or detail == "Not Found":
            detail = "接口不存在。"
        elif detail == "Method Not Allowed":
            detail = "该接口不支持这个请求方法。"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(code_map.get(exc.status_code, "HTTP_ERROR"), detail),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # 服务端日志只记错误类型，不记录请求体、密钥或堆栈细节
        logger.error("unhandled error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=error_body("INTERNAL_ERROR", "服务器内部错误，请稍后重试。"),
        )
