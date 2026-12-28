"""Log in through the real API, only against explicitly isolated verification data."""

import secrets
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import PROJECT_DIR

_PASSWORD = secrets.token_urlsafe(32)


def anonymous(app):
    return TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 4401))


def owner_client(app):
    folder = Path(app.state.settings.data_dir).resolve()
    if not folder.is_relative_to(Path(tempfile.gettempdir()).resolve()) or folder.is_relative_to(
        (PROJECT_DIR / "data").resolve()
    ):
        raise ValueError("verification requires temporary data")
    client = anonymous(app)
    initial = client.get("/api/auth/session").json()["setup_required"]
    login = {"username": "verify-owner", "password": _PASSWORD}
    response = (
        client.post("/api/auth/setup", json={**login, "name": "验收管理员"})
        if initial
        else client.post("/api/auth/login", json=login)
    )
    response.raise_for_status()
    return client
