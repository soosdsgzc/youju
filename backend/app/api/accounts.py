"""Session boundary for every interactive API. The delivery API has its own credentials."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError, error_body
from app.schemas.accounts import (
    BatchAccess,
    BatchAccessRequest,
    ChangePassword,
    CreateMember,
    Directory,
    EditMember,
    Input,
    Login,
    Member,
    ResetMember,
    Session,
    Setup,
    SwitchMember,
)
from app.services import accounts
from app.services.workspace_store import WorkspaceStore


def local(request: Request):
    if (
        not request.client
        or request.client.host not in ("127.0.0.1", "::1")
        or not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::\d{1,5})?", request.headers.get("host", ""))
        or "origin" in request.headers
    ):
        raise AppError("LOCAL_ONLY", "仅接受本机接入程序或工作台的请求。", 403)


def root(request: Request):
    return request.app.state.settings.data_dir


def token(request: Request):
    return request.cookies.get(accounts.COOKIE, "")


def current(request: Request, *, touch: bool = True):
    actor, _ = accounts.inspect_session(root(request), token(request), touch=touch)
    if actor is None or request.headers.get("x-youju-visit", actor.user.visit) != actor.user.visit:
        raise accounts.expired()
    return actor


def authenticated(request: Request):
    local(request)
    actor = current(request)
    if actor.user.must_change:
        raise AppError("CHANGE_REQUIRED", "首次登录，请先更换临时密码。", 403)
    request.state.actor = actor
    return actor


def administrator(request: Request):
    actor = authenticated(request)
    if not actor.admin:
        raise AppError("ADMIN_ONLY", "此操作仅限管理员。", 403)
    return actor


def personal_store(request: Request) -> WorkspaceStore:
    actor = request.state.actor
    if actor.admin:
        return request.app.state.store
    return WorkspaceStore(root(request) / "members" / actor.user.id, actor=actor)


def check_model_access(request: Request):
    if not current(request, touch=False).user.can_analyze:
        raise AppError("ANALYSIS_DENIED", "当前账号未获准调用 AI 分析，请联系管理员。", 403)


async def protect_response(request: Request, call_next):
    response = await call_next(request)
    # Consent or access may have changed while a long request was in progress.
    if getattr(request.state, "actor", None) is not None and response.status_code < 400:
        try:
            await run_in_threadpool(current, request, touch=False)
        except AppError as exc:
            response = JSONResponse(error_body(exc.code, exc.message), status_code=exc.status_code)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


router = APIRouter(prefix="/api/auth", dependencies=[Depends(local)], tags=["账号"])
admin = APIRouter(prefix="/api/admin", dependencies=[Depends(administrator)], tags=["管理台"])


def signed_in(response: Response, result):
    user, value = result
    response.set_cookie(
        accounts.COOKIE, value, httponly=True, samesite="strict", path="/api", max_age=accounts.LIFETIME
    )
    return Session(setup_required=False, user=user)


@router.get("/session", response_model=Session)
def session(request: Request):
    actor, setup_required = accounts.inspect_session(root(request), token(request))
    return Session(setup_required=setup_required, user=actor.user if actor else None)


@router.post("/setup", response_model=Session)
def setup(req: Setup, request: Request, response: Response):
    return signed_in(response, accounts.setup(root(request), req))


@router.post("/login", response_model=Session)
def login(req: Login, request: Request, response: Response):
    return signed_in(response, accounts.login(root(request), req))


@router.post("/change", response_model=Session)
def change(req: ChangePassword, request: Request, response: Response):
    current(request, touch=False)
    return signed_in(response, accounts.change(root(request), token(request), req))


@router.post("/logout", response_model=Session)
def logout(req: Input, request: Request, response: Response):
    if request.headers.get("x-youju-visit"):
        current(request, touch=False)
    accounts.logout(root(request), token(request))
    response.delete_cookie(accounts.COOKIE, path="/api", httponly=True, samesite="strict")
    return Session(setup_required=False, user=None)


@admin.post("/list", response_model=Directory)
def directory(req: Input, request: Request):
    return accounts.directory(root(request))


@admin.post("/batch-access", response_model=BatchAccess)
def batch_access(req: BatchAccessRequest, request: Request):
    """Read this batch's audience or apply versioned edits to it in one transaction."""
    return accounts.batch_access(root(request), token(request), req)


@admin.post("/create", response_model=Member)
def create_member(req: CreateMember, request: Request):
    return accounts.manage(root(request), token(request), req)


@admin.post("/update", response_model=Member)
def edit_member(req: EditMember, request: Request):
    return accounts.manage(root(request), token(request), req)


@admin.post("/switch", response_model=Member)
def switch_member(req: SwitchMember, request: Request):
    return accounts.manage(root(request), token(request), req)


@admin.post("/reset", response_model=Member)
def reset_member(req: ResetMember, request: Request):
    return accounts.manage(root(request), token(request), req)
