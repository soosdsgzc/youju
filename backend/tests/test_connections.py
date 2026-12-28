"""End-to-end local ingestion with an isolated on-disk inbox. Never print credentials or payloads."""

from __future__ import annotations

import io
import json
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.api.connections import PATH
from app.core.config import PROJECT_DIR
from app.core.errors import AppError
from tests.conftest import TASK_TABLE, model_response, upload

CONSOLE = {"X-Youju-Console": "local"}


@pytest.fixture
def local(app_factory):
    def create(**kwargs):
        client, model = app_factory(**kwargs)
        local_client = TestClient(client.app, client=("127.0.0.1", 3441), base_url="http://127.0.0.1:8000")
        local_client.cookies.update(client.cookies)
        return local_client, model

    return create


def op(client, action, **params):
    return client.post("/api/connections/" + action, json=params, headers=CONSOLE)


def source(client, name="研发", scope="both"):
    created = op(client, "create", name=name, scope=scope)
    assert created.status_code == 200 and set(created.json()) == {"source_id"}
    return created.json()["source_id"]


def secret_path(client, sid):
    return client.app.state.settings.data_dir / "connections" / sid / ".env"


def submit(client, sid, data=None, **kwargs):
    value = secret_path(client, sid).read_text().strip().split("=", 1)[1]
    params = {
        "headers": {
            "Authorization": "Bearer " + value,
            "content-type": "application/json",
            **kwargs.pop("headers", {}),
        }
    }
    if data is not None:
        params["json"] = data
    return client.post(PATH, **params, **kwargs)


def payload(**params):
    data = json.loads((PROJECT_DIR / "scripts/connect/example.json").read_text())
    return {**data, "batch_id": "stage-01", **params}


def test_delivery_isolated_before_selection_and_billing_guard(local):
    c, model = local(responses=[model_response()])
    sid = source(c)
    response = submit(c, sid, payload())
    assert response.status_code == 200
    delivered = response.json()
    assert delivered["task_count"] == 4 and delivered["message_count"] == 6
    assert not delivered["duplicate"] and not delivered["sample"]
    assert c.get("/api/conversations").json()["entries"] == []
    inbox = op(c, "list")
    assert inbox.json()["pending"] == 1
    assert inbox.json()["sources"][0]["received"] == 1
    assert "林川" not in inbox.text
    rid = delivered["receipt_id"]
    w = op(c, "open", receipt_id=rid).json()
    assert w["analysis"] is None and w["files"]["chat"]["record_count"] == 6
    assert w["company_sources"][0]["name"] == "研发" and w["new_record_count"] == 6
    assert op(c, "list").json()["pending"] == 0
    assert op(c, "open", receipt_id=rid).json()["workspace_id"] == w["workspace_id"]
    assert len(c.get("/api/conversations").json()["entries"]) == 1
    version = {"workspace_id": w["workspace_id"], "revision": w["revision"]}
    blocked = c.post("/api/analyze", json=version)
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "COMPANY_CONSENT"
    assert c.post("/api/analyze", json={**version, "confirm_company_data": "true"}).status_code == 400
    assert not model.calls
    c.post("/api/analyze", json={**version, "confirm_company_data": True})
    assert len(model.calls) >= 1


def test_non_local_control_or_push_is_denied(local):
    c, _ = local()
    sid = source(c)
    assert c.post(PATH, json=payload()).status_code == 401
    assert c.post("/api/connections/list", json={}).status_code == 403
    for extra in (
        {"Origin": "https://other.invalid"},
        {"Host": "untrusted.invalid"},
        {"Authorization": "x"},
    ):
        assert c.post("/api/connections/list", json={}, headers={**CONSOLE, **extra}).status_code == 403
    assert submit(c, sid, payload(), headers={"Origin": "http://127.0.0.1:8000"}).status_code == 403
    remote = TestClient(c.app, base_url="http://127.0.0.1:8000", client=("192.0.2.8", 1300))
    assert submit(remote, sid, payload()).status_code == 403
    assert op(remote, "list").status_code == 403
    assert not op(c, "list").json()["batches"]


def test_no_secret_or_business_records_in_package_inbox_or_audit(local):
    c, _ = local()
    sid = source(c)
    path = secret_path(c, sid)
    assert path.stat().st_mode & 0o077 == 0
    assert path.parent.stat().st_mode & 0o077 == 0
    data = payload()
    data["messages"][0]["content"] = "non-logging-check-190"
    r = submit(c, sid, data)
    assert r.status_code == 200
    bundle = c.get("/api/connections/kit", headers=CONSOLE)
    assert bundle.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(bundle.content)) as z:
        assert set(z.namelist()) == {
            "example.json",
            "openapi.json",
            "requirements-mcp.txt",
            "README.md",
            "mcp_server.py",
            "send.py",
        }
        contract = json.loads(z.read("openapi.json"))
        assert list(contract["paths"]) == [PATH]
        assert "Receipt" in contract["components"]["schemas"]
        assert contract["paths"][PATH]["post"]["security"] == [{"LocalSource": []}]
        kit = b"".join(z.read(n) for n in z.namelist())
    safe = (
        kit
        + op(c, "list").content
        + r.content
        + (c.app.state.settings.data_dir / "audit.jsonl").read_bytes()
    )
    assert b"non-logging-check-190" not in safe
    assert not (path.read_bytes().strip().split(b"=", 1)[1] in safe)
    assert c.get("/api/connections/kit").status_code == 403


def test_scopes_pause_resume_and_concurrent_config_updates(local):
    c, _ = local()
    sid = source(c, scope="tasks")
    assert op(c, "create", name=" 研发 ", scope="tasks").status_code == 409
    assert op(c, "create", name="../恶意路径", scope="both").status_code == 400
    assert op(c, "create", name=" ", scope="both").status_code == 400
    assert submit(c, sid, payload()).status_code == 403
    assert submit(c, sid, payload(messages=[])).status_code == 200
    assert op(c, "switch", source_id=sid, enabled=False, version=1).status_code == 200
    assert submit(c, sid, payload(messages=[])).status_code == 403
    assert op(c, "sample", source_id=sid).status_code == 403
    assert op(c, "switch", source_id=sid, enabled=True, version=1).status_code == 409
    assert op(c, "switch", source_id=sid, enabled=True, version=2).status_code == 200
    assert submit(c, sid, payload(messages=[])).json()["duplicate"]
    assert op(c, "list").json()["pending"] == 1


def test_separate_inputs_reuse_task_table_conflicts_and_recovery(local):
    c, _ = local()
    t = source(c, scope="tasks")
    m = source(c, name="项目群", scope="messages")
    rid = submit(c, m, payload(tasks=[])).json()["receipt_id"]
    assert op(c, "open", receipt_id=rid).status_code == 400
    assert submit(c, m, payload()).status_code == 403
    delivered = submit(c, t, payload(messages=[])).json()
    w = op(c, "open", receipt_id=delivered["receipt_id"]).json()
    assert w["files"]["chat"] is None
    version = {"workspace_id": w["workspace_id"], "revision": w["revision"]}
    assert op(c, "open", receipt_id=rid, workspace_id=w["workspace_id"], revision=23).status_code == 409
    mismatch = submit(c, m, payload(project="另一个项目", tasks=[], batch_id="m-02")).json()["receipt_id"]
    assert op(c, "open", receipt_id=mismatch, **version).status_code == 409
    w2 = op(c, "open", receipt_id=rid, **version).json()
    assert w2["revision"] == 2 and len(w2["company_sources"]) == 2
    assert w2["files"]["chat"]["record_count"] == 6
    revived, _ = local()
    assert op(revived, "open", receipt_id=rid, **version).json()["revision"] == 2
    assert op(revived, "list").json()["pending"] == 1
    assert (
        op(revived, "open", receipt_id=rid, workspace_id="ws_0123456789ab", revision=1).status_code == 409
    )


def test_manual_csv_plus_incoming_messages(local):
    c, model = local()
    w = upload(c, task_table=TASK_TABLE).json()
    m = source(c, scope="messages")
    receipt = submit(c, m, payload(tasks=[])).json()
    result = op(c, "open", receipt_id=receipt["receipt_id"], workspace_id=w["workspace_id"], revision=1)
    assert result.status_code == 200 and not model.calls
    assert result.json()["tasks"] == w["tasks"]
    assert len(result.json()["chats"]) == 6
    second = submit(c, m, payload(tasks=[], batch_id="next-02")).json()
    assert (
        op(
            c, "open", receipt_id=second["receipt_id"], workspace_id=w["workspace_id"], revision=2
        ).status_code
        == 409
    )


def test_concurrent_duplicate_and_changed_retry(local):
    c, _ = local()
    sid = source(c)
    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(lambda _: submit(c, sid, payload()).json(), range(6)))
    assert sum(not r["duplicate"] for r in receipts) == 1
    rid = receipts[0]["receipt_id"]
    assert all(r["receipt_id"] == rid for r in receipts)
    assert submit(c, sid, payload(project="不同内容")).status_code == 409
    with ThreadPoolExecutor(max_workers=4) as pool:
        selected = list(pool.map(lambda _: op(c, "open", receipt_id=rid).json(), range(5)))
    assert len({w["workspace_id"] for w in selected}) == 1
    assert len(c.get("/api/conversations").json()["entries"]) == 1
    other = source(c, name="另一来源")
    assert submit(c, other, payload()).json()["receipt_id"] != rid


def test_recover_interrupted_assignment_after_workspace_save(local, monkeypatch):
    from app.services import deliveries

    c, _ = local()
    sid = source(c)
    rid = submit(c, sid, payload()).json()["receipt_id"]
    real = deliveries._remember_target

    def fail_finish(*args, **kwargs):
        if kwargs.get("done"):
            raise AppError("INTERRUPTED", "模拟中断", 503)
        return real(*args, **kwargs)

    monkeypatch.setattr(deliveries, "_remember_target", fail_finish)
    assert op(c, "open", receipt_id=rid).status_code == 503
    monkeypatch.setattr(deliveries, "_remember_target", real)
    revived, _ = local()
    result = op(revived, "open", receipt_id=rid)
    assert result.status_code == 200
    assert len(revived.get("/api/conversations").json()["entries"]) == 1
    assert not op(revived, "list").json()["pending"]


@pytest.mark.parametrize(
    "patch",
    [
        {"tasks": [], "messages": []},
        {"batch_id": "../old"},
        {"project": "test/name"},
        {"project": "  "},
        {"workspace_id": "ws_00000000"},
        {"tasks": [payload()["tasks"][0]] * 2},
        {"messages": [payload()["messages"][0], {**payload()["messages"][0], "content": "不同"}]},
        {"messages": [{"id": "1", "source": "a", "content": "b"}]},
        {"tasks": [{**payload()["tasks"][0], "id": "a\u0000"}]},
        {"batch_id": 123},
    ],
)
def test_reject_invalid_batch_without_echo(local, patch):
    c, _ = local()
    r = submit(c, source(c), payload(**patch))
    assert r.status_code == 400 and set(r.json()) == {"error"}
    assert "林川" not in r.text and "workspace_id" not in r.text
    assert op(c, "list").json()["pending"] == 0


def test_body_size_and_encoding_limits(local):
    c, _ = local(max_upload_bytes=256)
    sid = source(c)
    assert submit(c, sid, payload()).status_code == 413
    assert submit(c, sid, content=iter([b"[" * 100, b"x" * 220])).status_code == 413
    assert submit(c, sid, content=b"\xff").status_code == 400
    assert submit(c, sid, content=b'{"tasks":[],"tasks":[]}').json()["error"]["code"] == "BATCH_JSON"
    assert submit(c, sid, content=b"ignored", headers={"content-type": "text/plain"}).status_code == 415
    assert submit(c, sid, content=b"{}", headers={"content-encoding": "gzip"}).status_code == 415


def test_real_and_sample_separate_filter_and_paging(local):
    c, _ = local()
    sid = source(c)
    sample = op(c, "sample", source_id=sid).json()
    again = submit(c, sid, payload(batch_id="example-01")).json()
    assert sample["sample"] and again["duplicate"] and again["receipt_id"] == sample["receipt_id"]
    assert op(c, "list").json()["sources"][0]["received"] == 0
    for index in range(30):
        assert submit(c, sid, payload(batch_id=f"real-{index}")).status_code == 200
    page = op(c, "list").json()
    assert len(page["batches"]) == 30 and page["pending"] == 31
    last = op(c, "list", before=page["before"]).json()
    assert len(last["batches"]) == 1 and last["batches"][0]["sample"]
    assert len(op(c, "list", query="real-26").json()["batches"]) == 1


def test_first_visit_is_read_only_and_credential_permissions_checked(local):
    c, _ = local()
    folder = c.app.state.settings.data_dir / "connections"
    assert op(c, "list").json()["sources"] == []
    assert not folder.exists()
    sid = source(c)
    path = secret_path(c, sid)
    path.chmod(0o640)
    assert submit(c, sid, payload()).status_code == 401
    path.chmod(0o600)
    assert submit(c, sid, payload()).status_code == 200


@pytest.mark.parametrize("scope", ["tasks", "messages", "both"])
def test_public_example_rejects_arbitrary_material(local, scope):
    c, _ = local()
    sid = source(c, scope=scope)
    data = payload(batch_id="example-01")
    if scope != "both":
        data.pop("tasks" if scope == "messages" else "messages")
    wrong = submit(c, sid, {**data, "project": "其他项目"})
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "SAMPLE_RESERVED"
    assert op(c, "list").json()["pending"] == 0
    assert submit(c, sid, data).json()["sample"]
    assert op(c, "sample", source_id=sid).json()["duplicate"]
