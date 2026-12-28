"""One authenticated delivery endpoint. Operator actions stay behind the local same-origin proxy."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool

from app.api.accounts import administrator, authenticated, local, personal_store
from app.core.config import PROJECT_DIR
from app.core.errors import AppError
from app.schemas.connections import (
    Delivery,
    Inbox,
    InboxPage,
    NewSource,
    OpenDelivery,
    Receipt,
    SourceRequest,
    SwitchSource,
)
from app.services import connections
from app.services.deliveries import open_delivery

PATH = "/api/connect/v1/batches"
bearer = HTTPBearer(scheme_name="LocalSource", auto_error=False)


def _operator(request: Request):
    if request.headers.get("x-youju-console") != "local" or "authorization" in request.headers:
        raise AppError("CONSOLE_REQUIRED", "请在本机工作台管理接入。", 403)


def _schema():
    schema = Delivery.model_json_schema()
    definitions = schema.pop("$defs")
    for key, name in (("tasks", "Task"), ("messages", "Message")):
        schema["properties"][key]["items"] = definitions[name]
    schema["anyOf"] = [
        {"required": [key], "properties": {key: {"minItems": 1}}} for key in ("tasks", "messages")
    ]
    return schema


router = APIRouter(dependencies=[Depends(local)], tags=["企业资料"])
console = APIRouter(prefix="/api/connections", dependencies=[Depends(_operator)])
_error = {
    "type": "object",
    "required": ["error"],
    "properties": {
        "error": {
            "type": "object",
            "required": ["code", "message"],
            "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
        }
    },
}


@router.post(
    PATH,
    response_model=Receipt,
    openapi_extra={
        "requestBody": {"required": True, "content": {"application/json": {"schema": _schema()}}}
    },
    responses={
        code: {"description": reason, "content": {"application/json": {"schema": _error}}}
        for code, reason in (
            (400, "格式错误"),
            (401, "凭据无效"),
            (403, "来源受限"),
            (409, "批次冲突"),
            (413, "资料过大"),
            (415, "不支持的内容类型"),
            (503, "本机存储不可用"),
        )
    },
)
async def push(
    request: Request, credential: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)]
):
    """按来源和 batch_id 幂等接收。仅保存到本机收件列表，不调用模型或改动任务表。"""
    settings = request.app.state.settings
    sid = connections.authenticate(
        settings.data_dir, request.headers.get("authorization", "") if credential else ""
    )
    if (
        request.headers.get("content-type", "").split(";")[0].lower().strip() != "application/json"
        or request.headers.get("content-encoding", "identity").lower() != "identity"
    ):
        raise AppError("BATCH_TYPE", "请使用未压缩的 UTF-8 JSON。", 415)
    limit = min(settings.max_upload_bytes, 5 * 1024 * 1024)
    size = request.headers.get("content-length")
    if size and (not size.isdecimal() or len(size) > 12 or int(size) > limit):
        raise AppError("BATCH_TOO_LARGE", "资料超过本机接收上限，请拆分批次。", 413)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise AppError("BATCH_TOO_LARGE", "资料超过本机接收上限，请拆分批次。", 413)
        raw.extend(chunk)
    payload = await run_in_threadpool(connections.decode, bytes(raw))
    return await run_in_threadpool(connections.receive, settings, sid, payload)


@console.post("/list", response_model=Inbox, dependencies=[Depends(authenticated)])
def list_inbox(req: InboxPage, request: Request):
    endpoint = f"http://127.0.0.1:{request.url.port or 80}{PATH}"
    return connections.inbox(request.app.state.settings.data_dir, req, endpoint, request.state.actor)


@console.post("/create", dependencies=[Depends(administrator)], response_model=SourceRequest)
def create(req: NewSource, request: Request):
    return connections.create_source(request.app.state.settings.data_dir, req)


@console.post("/switch", dependencies=[Depends(administrator)], response_model=SourceRequest)
def switch(req: SwitchSource, request: Request):
    return connections.switch_source(request.app.state.settings.data_dir, req)


@console.post("/sample", dependencies=[Depends(administrator)], response_model=Receipt)
def sample(req: SourceRequest, request: Request):
    return connections.sample_batch(request.app.state.settings, req.source_id)


@console.post("/open", dependencies=[Depends(authenticated)])
def pick(req: OpenDelivery, request: Request) -> dict:
    return open_delivery(personal_store(request), request.app.state.settings, req)


@console.get("/kit", response_class=Response, dependencies=[Depends(administrator)])
def download_kit(request: Request):
    """Build from an explicit allowlist, never by zipping a project directory."""
    schema = request.app.openapi()
    public = {
        "openapi": schema["openapi"],
        "info": {"title": "NOEMA 有据 · 企业资料投递", "version": "1.0.0"},
        "servers": [{"url": f"http://127.0.0.1:{request.url.port or 80}"}],
        "paths": {PATH: schema["paths"][PATH]},
        "components": {
            "securitySchemes": {"LocalSource": schema["components"]["securitySchemes"]["LocalSource"]},
            "schemas": {"Receipt": schema["components"]["schemas"]["Receipt"]},
        },
    }
    output = io.BytesIO()
    try:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
            for filename in (
                "README.md",
                "example.json",
                "send.py",
                "requirements-mcp.txt",
                "mcp_server.py",
            ):
                path = PROJECT_DIR / "scripts" / "connect" / filename
                if path.is_symlink() or not path.is_file():
                    raise FileNotFoundError
                bundle.writestr(filename, path.read_bytes())
            bundle.writestr("openapi.json", json.dumps(public, ensure_ascii=False, indent=2))
    except OSError:
        raise AppError("KIT_MISSING", "接入包文件不完整，请检查本机安装目录。", 503) from None
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="youju-connect-v1.zip"',
            "Cache-Control": "no-store",
        },
    )


router.include_router(console)
