from __future__ import annotations

from contextlib import asynccontextmanager, nullcontext

from fastapi import FastAPI

from app.api import accounts
from app.api.connections import router as connections_router
from app.api.routes import public, router
from app.core.config import Settings, load_settings
from app.core.errors import register_error_handlers
from app.services.model_client import APIexModelClient
from app.services.workspace_store import WorkspaceStore


def create_app(settings: Settings | None = None, model_client=None) -> FastAPI:
    resolved = settings or load_settings()
    client = model_client or APIexModelClient(resolved)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        pool = client.connection_pool() if isinstance(client, APIexModelClient) else nullcontext()
        with pool:
            yield

    app = FastAPI(
        lifespan=lifespan,
        title="青禾任务核对台 API",
        version="0.1.0",
        description="本地任务核对后端 API（阶段 2-1：核心核对链路）",
    )
    app.state.settings = resolved
    app.state.store = WorkspaceStore(resolved.data_dir)
    app.state.model_client = client
    register_error_handlers(app)
    app.middleware("http")(accounts.protect_response)
    app.include_router(accounts.router)
    app.include_router(accounts.admin)
    app.include_router(public)
    app.include_router(router)
    app.include_router(connections_router)
    if resolved.cors_allowed_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved.cors_allowed_origins),
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type"],
        )
    return app


app = create_app()
