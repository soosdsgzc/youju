from __future__ import annotations

import secrets

from tests.conftest import CHAT_OK, TASK_TABLE, upload

_SIMULATED_CREDENTIAL = secrets.token_urlsafe(24)


def test_health_and_openapi(app_factory):
    client, _ = app_factory()
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["model"] == "glm-5.3-flash"
    assert data["prompt_version"] == "v4"
    assert data["api_key_configured"] is False
    assert "key" not in "".join(data.keys()).lower() or "api_key_configured" in data

    client_with_key, _ = app_factory(api_key=_SIMULATED_CREDENTIAL)
    assert client_with_key.get("/api/health").json()["api_key_configured"] is True

    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    for path in ("/api/health", "/api/import", "/api/analyze", "/api/decisions", "/api/export", "/api/continue"):
        assert path in paths


def test_unified_errors(app_factory):
    client, _ = app_factory()

    r = client.get("/api/does-not-exist")
    assert r.status_code == 404
    assert set(r.json()["error"]) == {"code", "message"}
    assert r.json()["error"]["code"] == "NOT_FOUND"

    r = client.post("/api/health")
    assert r.status_code == 405
    assert r.json()["error"]["code"] == "METHOD_NOT_ALLOWED"

    r = client.post("/api/analyze", json={"workspace_id": "ws_12345678"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "堆栈" not in r.json()["error"]["message"]

    r = client.post("/api/import")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "MISSING_FILE"


def test_import_file_validation(app_factory):
    client, _ = app_factory(max_upload_bytes=120)

    r = upload(client, task_table=TASK_TABLE, task_name="任务表.txt")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    r = upload(client, task_table=TASK_TABLE, task_name="../任务表.csv")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_FILENAME"

    r = upload(client, task_table=b"")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "EMPTY_FILE"

    r = upload(client, task_table=b"\xff\xfe\x00bad")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_ENCODING"

    r = upload(client, task_table=TASK_TABLE)
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_import_chat_only_and_new_workspace_flow(app_factory):
    client, _ = app_factory()
    r = upload(client, chat=CHAT_OK)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "TASK_TABLE_REQUIRED"

    r = upload(client, task_table=TASK_TABLE)
    assert r.status_code == 200
    data = r.json()
    assert data["files"]["task_table"]["task_count"] == 4
    assert data["files"]["chat"] is None
    assert data["history"]["has_history"] is False
    assert data["new_record_count"] == 0
    assert any("六列" in w for w in data["warnings"])
    workspace_id = data["workspace_id"]
    revision = data["revision"]

    r = upload(client, chat=CHAT_OK, workspace_id=workspace_id)
    assert r.status_code == 200
    data = r.json()
    assert data["revision"] == revision + 1
    assert data["files"]["chat"]["record_count"] == 2
    assert data["new_record_count"] == 2

    r = upload(client, chat=CHAT_OK, workspace_id=workspace_id)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CHAT_ALREADY_LOADED"

    r = upload(client, task_table=TASK_TABLE, workspace_id=workspace_id)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "TASK_TABLE_ALREADY_LOADED"

    r = client.get("/api/workspaces/ws_doesnotexist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "WORKSPACE_NOT_FOUND"

    r = client.get(f"/api/workspaces/{workspace_id}")
    assert r.status_code == 200
    assert r.json()["revision"] == revision + 1
