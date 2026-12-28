"""Authorization regression tests use independent, real cookies and throw-away credentials."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.core.config import Settings
from app.main import create_app
from app.services import accounts
from tests.authorized import anonymous
from tests.conftest import CHAT_OK, TASK_TABLE, FakeModelClient, model_response, upload
from tests.test_connections import CONSOLE, op, payload, source, submit


def secret():
    return secrets.token_urlsafe(24)


def setup(client, password=None):
    return client.post(
        "/api/auth/setup", json={"name": "管理员", "username": "owner", "password": password or secret()}
    )


def sign_in(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def create_member(admin, username="reader", **access):
    password = secret()
    response = admin.post(
        "/api/admin/create",
        json={"name": "资料员", "username": username, "password": password, "access": access},
    )
    response.raise_for_status()
    assert password not in response.text
    return response.json(), password


def target(member):
    return {"id": member["id"], "version": member["version"]}


def member_client(admin, username="reader", **access):
    _, initial = create_member(admin, username, **access)
    client = anonymous(admin.app)
    sign_in(client, username, initial).raise_for_status()
    password = secret()
    response = client.post("/api/auth/change", json={"current_password": initial, "password": password})
    response.raise_for_status()
    return client, password


def directory(c):
    r = c.post("/api/admin/list", json={})
    r.raise_for_status()
    return r.json()


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=tmp_path / "private", api_key=""), FakeModelClient([]))


def test_private_before_setup_and_after_signout(app):
    guest = anonymous(app)
    assert guest.get("/api/auth/session").json() == {"setup_required": True, "user": None}
    for route, verb in (
        ("conversations", "get"),
        ("workspaces/ws_12345678", "get"),
        ("connections/kit", "get"),
        ("import", "post"),
        ("admin/list", "post"),
        ("analyze", "post"),
        ("export", "post"),
        ("connections/list", "post"),
    ):
        assert getattr(guest, verb)("/api/" + route, headers=CONSOLE).status_code == 401
    assert (
        guest.post("/api/auth/setup", json={}, headers={"Origin": "https://other.invalid"}).status_code
        == 403
    )
    result = setup(guest)
    result.raise_for_status()
    assert result.json()["user"]["role"] == "admin"
    cookie = result.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    assert "no-store" in result.headers["cache-control"]
    assert setup(guest).status_code == 409
    copied = anonymous(app)
    copied.cookies.update(guest.cookies)
    assert guest.get("/api/conversations", headers={"X-Youju-Visit": "stale"}).status_code == 401
    assert guest.post("/api/auth/logout", json={}).status_code == 200
    assert copied.get("/api/conversations").status_code == 401
    assert guest.get("/api/auth/session").json() == {"setup_required": False, "user": None}


def test_first_admin_is_atomic_and_cannot_be_disabled(app):
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: setup(anonymous(app)), range(4)))
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409]
    user = next(r for r in results if r.status_code == 200)
    owner = anonymous(app)
    owner.cookies.update(user.cookies)
    info = {"id": user.json()["user"]["id"], "version": 1}
    for verb, data in [
        ("switch", {"enabled": False}),
        ("reset", {"password": secret()}),
        ("update", {"access": {}}),
    ]:
        assert owner.post("/api/admin/" + verb, json={**info, **data}).status_code == 404
    assert directory(owner)["members"] == []


def test_owner_keeps_original_workspaces_and_database_loss_is_closed(app):
    from app.services.practice import open_practice

    w = open_practice(app.state.store, app.state.settings.max_upload_bytes)
    path = app.state.store.path_for(w["workspace_id"])
    original = path.read_bytes()
    admin = anonymous(app)
    setup(admin).raise_for_status()
    assert admin.get("/api/workspaces/" + w["workspace_id"]).status_code == 200
    assert path.read_bytes() == original
    reader, _ = member_client(admin)
    assert reader.get("/api/workspaces/" + w["workspace_id"]).status_code == 404
    root = app.state.settings.data_dir
    (root / "identity" / "accounts.sqlite3").rename(root / "identity" / "lost-test.sqlite3")
    assert setup(anonymous(app)).status_code == 503


def test_no_cleartext_or_credential_reflection(app):
    c = anonymous(app)
    value = secret()
    r = c.post(
        "/api/auth/setup", json={"name": "ok", "username": "bad input", "password": value, value: 1}
    )
    assert r.status_code == 400 and value not in r.text
    assert setup(c, "short").status_code == 400
    r = setup(c, value)
    r.raise_for_status()
    assert value not in r.text
    member, temp = create_member(c)
    session = c.cookies.get(accounts.COOKIE)
    assert session not in r.text
    data = directory(c)
    assert member in data["members"] and not any(key in member for key in ("password", "password_hash"))
    root = app.state.settings.data_dir
    for path in root.rglob("*"):
        if path.is_file():
            assert all(raw.encode() not in path.read_bytes() for raw in (value, temp, session))
    assert ((root / "identity" / "accounts.sqlite3").stat().st_mode & 0o077) == 0


def test_expiry_throttling_and_password_rotation(app, monkeypatch):
    c = anonymous(app)
    base = accounts._now()
    password = secret()
    setup(c, password).raise_for_status()
    member, temp = create_member(c)
    other = anonymous(app)
    assert sign_in(other, "owner", password).is_success
    fresh = secret()
    assert c.post("/api/auth/change", json={"password": fresh, "current_password": password}).is_success
    assert other.get("/api/conversations").status_code == 401
    assert sign_in(other, "owner", password).status_code == 401
    assert sign_in(other, "owner", fresh).is_success
    for _ in range(8):
        assert sign_in(other, member["username"], secret()).status_code == 401
    assert sign_in(other, member["username"], temp).status_code == 429
    monkeypatch.setattr(accounts, "_now", lambda: base + accounts.IDLE - 10)
    assert c.get("/api/auth/session").json()["user"]
    monkeypatch.setattr(accounts, "_now", lambda: base + accounts.IDLE + 10)
    assert c.get("/api/conversations").status_code == 401
    assert sign_in(other, member["username"], temp).is_success
    monkeypatch.setattr(accounts, "_now", lambda: base + accounts.TEMPORARY + 10)
    assert sign_in(other, member["username"], temp).status_code == 403


def test_admin_lifecycle_stale_updates_and_password_recovery(app_factory):
    admin, _ = app_factory()
    m, temp = create_member(admin)
    bad = {"username": "Reader", "name": "同名", "password": secret()}
    assert admin.post("/api/admin/create", json=bad).status_code == 409
    assert (
        admin.post("/api/admin/create", json={**bad, "username": "root2", "role": "admin"}).status_code
        == 400
    )
    reader = anonymous(admin.app)
    assert sign_in(reader, "Reader", temp).json()["user"]["must_change"]
    assert reader.get("/api/conversations").status_code == 403
    assert (
        reader.post("/api/auth/change", json={"current_password": temp, "password": temp}).status_code
        == 400
    )
    password = secret()
    assert reader.post(
        "/api/auth/change", json={"current_password": temp, "password": password}
    ).is_success
    assert admin.post("/api/admin/switch", json={**target(m), "enabled": False}).status_code == 409
    m = directory(admin)["members"][0]
    assert not m["must_change"] and m["last_login"]
    for verb, extra in (
        ("list", {}),
        ("switch", {"enabled": False}),
        ("update", {"access": {"can_analyze": True}}),
        ("reset", {"password": secret()}),
        ("create", bad),
    ):
        assert reader.post("/api/admin/" + verb, json={**target(m), **extra}).status_code == 403
    for verb in ("create", "switch", "sample"):
        assert op(reader, verb).status_code == 403
    assert reader.get("/api/connections/kit", headers=CONSOLE).status_code == 403
    disabled = admin.post("/api/admin/switch", json={**target(m), "enabled": False}).json()
    assert not disabled["enabled"] and reader.get("/api/conversations").status_code == 401
    assert sign_in(reader, "reader", password).status_code == 401
    enabled = admin.post("/api/admin/switch", json={**target(disabled), "enabled": True}).json()
    assert enabled["enabled"] and reader.get("/api/conversations").status_code == 401
    assert sign_in(reader, "reader", password).is_success
    reset = secret()
    assert admin.post("/api/admin/reset", json={**target(enabled), "password": reset}).is_success
    assert reader.get("/api/conversations").status_code == 401
    assert sign_in(reader, "reader", password).status_code == 401
    assert sign_in(reader, "reader", reset).json()["user"]["must_change"]


def denied_everywhere(client, w):
    wid = w["workspace_id"]
    ref = {"workspace_id": wid, "revision": w["revision"]}
    for path in ("workspaces/" + wid, "conversations/" + wid + "/1"):
        assert client.get("/api/" + path).status_code == 404
    for route in ("continue", "analyze", "export"):
        assert client.post("/api/" + route, json=ref).status_code == 404
    assert (
        client.post(
            "/api/conversations/question",
            json={**ref, "batch_seq": 1, "question": "进展", "turn_id": "12345678"},
        ).status_code
        == 404
    )
    assert wid not in client.get("/api/conversations").text


def test_personal_workspace_and_model_rights(app_factory):
    admin, model = app_factory()
    reader, _ = member_client(admin)
    other, _ = member_client(admin, "other")
    w = upload(reader, TASK_TABLE, CHAT_OK).json()
    denied_everywhere(other, w)
    denied_everywhere(admin, w)
    assert reader.get("/api/workspaces/" + w["workspace_id"]).is_success
    assert (
        reader.post(
            "/api/analyze", json={"workspace_id": w["workspace_id"], "revision": w["revision"]}
        ).status_code
        == 403
    )
    assert not model.calls
    assert op(reader, "list").json() == {
        "sources": [],
        "batches": [],
        "before": None,
        "pending": 0,
        "endpoint": "",
    }


def test_approved_receipt_source_and_private_progress(app_factory):
    admin, model = app_factory()
    sid = source(admin)
    other = source(admin, "隐藏来源")
    rid = submit(admin, sid, payload()).json()["receipt_id"]
    hidden = submit(admin, other, payload(project="经理私有批次")).json()["receipt_id"]
    owner_w = op(admin, "open", receipt_id=rid).json()
    no_access, _ = member_client(admin, "observer")
    reader, password = member_client(admin, batches=[rid])
    contributor, _ = member_client(admin, "contributor", sources=[sid], can_analyze=True)
    later = submit(admin, sid, payload(batch_id="future")).json()["receipt_id"]
    assert op(no_access, "list").json()["pending"] == 0
    assert op(no_access, "open", receipt_id=rid).status_code == 404
    first = op(reader, "list").json()
    assert (
        first["pending"] == 1 and first["sources"] == [] and first["batches"][0]["workspace_id"] is None
    )
    for c in (reader, contributor):
        result = op(c, "list", query="经理")
        assert (
            result.json()["batches"] == []
            and "隐藏来源" not in result.text
            and hidden not in result.text
        )
        assert op(c, "open", receipt_id=hidden).status_code == 404
    assert op(reader, "open", receipt_id=later).status_code == 404
    assert op(contributor, "list").json()["pending"] == 2
    for account, count in ((no_access, 0), (reader, 1), (contributor, 2), (admin, 2)):
        assert op(account, "list", count_only=True).json() == {
            "pending": count,
            "sources": [],
            "batches": [],
            "before": None,
            "endpoint": "",
        }
    w = op(reader, "open", receipt_id=rid).json()
    second = op(contributor, "open", receipt_id=rid).json()
    assert len({owner_w["workspace_id"], w["workspace_id"], second["workspace_id"]}) == 3
    assert op(reader, "list").json()["pending"] == 0
    assert op(reader, "list", count_only=True).json()["pending"] == 0
    index = reader.get("/api/conversations").json()["entries"]
    assert len(index) == 1 and index[0]["project"] == payload()["project"]
    assert (
        index[0]["references"] == ["stage-01"] and index[0]["table"] == w["files"]["task_table"]["name"]
    )
    assert index[0]["has_chat"] and not index[0]["exported"]
    assert op(contributor, "list").json()["pending"] == 1
    for c, p in ((admin, owner_w), (reader, w), (contributor, second)):
        assert op(c, "open", receipt_id=rid).json()["workspace_id"] == p["workspace_id"]
    denied_everywhere(reader, second)
    denied_everywhere(contributor, w)
    assert not model.calls

    m = next(m for m in directory(admin)["members"] if m["username"] == "reader")
    assert (
        admin.post(
            "/api/admin/update", json={**target(m), "access": {"batches": [secrets.token_hex(16)]}}
        ).status_code
        == 409
    )
    result = admin.post("/api/admin/update", json={**target(m), "access": {}})
    result.raise_for_status()
    assert reader.get("/api/workspaces/" + w["workspace_id"]).status_code == 401
    assert sign_in(reader, "reader", password).is_success
    denied_everywhere(reader, w)
    assert reader.get("/api/conversations").json() == {"entries": [], "unreadable": 0}
    assert op(reader, "list").json()["pending"] == 0
    assert op(reader, "open", receipt_id=rid).status_code == 404
    assert (
        admin.post(
            "/api/admin/update",
            json={**target(result.json()), "access": {"sources": [sid], "batches": [rid]}},
        ).json()["access"]["batches"]
        == []
    )
    assert sign_in(reader, "reader", password).is_success
    assert op(reader, "open", receipt_id=rid).json()["workspace_id"] == w["workspace_id"]


def test_revoked_while_analyzing_never_returns_preview(app_factory):
    admin, model = app_factory()
    reader, _ = member_client(admin, can_analyze=True)
    w = upload(reader, TASK_TABLE, CHAT_OK).json()
    started, proceed = Event(), Event()
    original = model.complete
    model.responses = [model_response()]

    def blocked(messages):
        started.set()
        assert proceed.wait(10)
        return original(messages)

    model.complete = blocked
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(
            reader.post,
            "/api/analyze",
            json={"workspace_id": w["workspace_id"], "revision": w["revision"]},
        )
        assert started.wait(10)
        try:
            m = directory(admin)["members"][0]
            assert admin.post("/api/admin/switch", json={**target(m), "enabled": False}).is_success
        finally:
            proceed.set()
        response = result.result()
    assert response.status_code == 401 and set(response.json()) == {"error"}


def test_partial_revoke_never_reopens_mixed_workspace(app_factory):
    admin, _ = app_factory()
    table = submit(admin, source(admin, "任务", "tasks"), payload(messages=[])).json()["receipt_id"]
    chat = submit(admin, source(admin, "消息", "messages"), payload(tasks=[])).json()["receipt_id"]
    reader, password = member_client(admin, batches=[table, chat])
    w = op(reader, "open", receipt_id=table).json()
    combined = op(
        reader, "open", receipt_id=chat, workspace_id=w["workspace_id"], revision=w["revision"]
    ).json()
    assert len(combined["chats"]) == 6
    m = directory(admin)["members"][0]
    change = admin.post("/api/admin/update", json={**target(m), "access": {"batches": [table]}})
    change.raise_for_status()
    sign_in(reader, "reader", password).raise_for_status()
    denied_everywhere(reader, combined)
    visible = op(reader, "list").json()
    assert visible["pending"] == 1 and len(visible["batches"]) == 1
    assert visible["batches"][0]["workspace_id"] is None
    isolated = op(reader, "open", receipt_id=table).json()
    assert isolated["workspace_id"] != w["workspace_id"]
    assert isolated["tasks"] == w["tasks"] and isolated["files"]["chat"] is None
    assert op(reader, "open", receipt_id=chat).status_code == 404
    assert op(reader, "list").json()["pending"] == 0
    admin.post(
        "/api/admin/update", json={**target(change.json()), "access": {"batches": [table, chat]}}
    ).raise_for_status()
    sign_in(reader, "reader", password).raise_for_status()
    assert reader.get("/api/workspaces/" + w["workspace_id"]).json()["chats"] == combined["chats"]


def batch_viewers(client, rid, *changes):
    return client.post("/api/admin/batch-access", json={"receipt_id": rid, "changes": list(changes)})


def test_batch_access_grants_only_this_receipt_and_rechecks_all_sessions(app_factory):
    admin, model = app_factory()
    sid, sid2 = source(admin), source(admin, "其他")
    rid = submit(admin, sid, payload()).json()["receipt_id"]
    other = submit(admin, sid2, payload()).json()["receipt_id"]
    alice, password = member_client(admin, "alice", batches=[other], can_analyze=True)
    bob, _ = member_client(admin, "bob", sources=[sid])
    carol, _ = member_client(admin, "carol")
    assert batch_viewers(alice, rid).status_code == 403
    assert batch_viewers(anonymous(admin.app), rid).status_code == 401
    assert batch_viewers(admin, secrets.token_hex(16)).status_code == 404
    people = batch_viewers(admin, rid).json()
    assert people["updated"] == 0
    assert {p["username"]: p["via"] for p in people["members"]} == {
        "alice": "none",
        "bob": "source",
        "carol": "none",
    }
    assert (
        other not in str(people) and "password" not in str(people) and "can_analyze" not in str(people)
    )
    grants = [{**target(p), "allow": True} for p in people["members"] if p["via"] == "none"]
    assert batch_viewers(alice, rid, *grants).status_code == 403
    saved = batch_viewers(admin, rid, *grants).json()
    assert saved["updated"] == 2 and all(p["via"] != "none" for p in saved["members"])
    assert (
        alice.get("/api/conversations").status_code == carol.get("/api/conversations").status_code == 401
    )
    assert bob.get("/api/conversations").is_success
    assert sign_in(alice, "alice", password).json()["user"]["can_analyze"]
    later = submit(admin, sid, payload(batch_id="later")).json()["receipt_id"]
    assert op(alice, "open", receipt_id=later).status_code == 404
    assert op(bob, "list").json()["pending"] == 2
    w = op(alice, "open", receipt_id=rid).json()
    change = {**target(next(m for m in saved["members"] if m["username"] == "alice")), "allow": False}
    assert batch_viewers(admin, rid, change).json()["updated"] == 1
    assert alice.get("/api/conversations").status_code == 401
    sign_in(alice, "alice", password).raise_for_status()
    denied_everywhere(alice, w)
    assert [r["receipt_id"] for r in op(alice, "list").json()["batches"]] == [other]
    assert not model.calls


def test_batch_grants_conflict_rolls_back_the_whole_edit(app_factory):
    admin, _ = app_factory()
    sid = source(admin)
    rid = submit(admin, sid, payload()).json()["receipt_id"]
    reader, _ = member_client(admin, "reader", sources=[sid])
    editor, _ = member_client(admin, "editor")
    people = {p["username"]: p for p in batch_viewers(admin, rid).json()["members"]}
    edit = {**target(people["editor"]), "allow": True}
    inherited = {**target(people["reader"]), "allow": False}
    assert batch_viewers(admin, rid, edit, inherited).status_code == 409
    assert batch_viewers(admin, rid, edit, edit).status_code == 400
    assert batch_viewers(admin, rid, edit, {**inherited, "version": 95}).status_code == 409
    assert batch_viewers(admin, rid, edit, {**inherited, "id": secrets.token_hex(16)}).status_code == 409
    assert batch_viewers(admin, rid, {**edit, "allow": "true"}).status_code == 400
    assert op(editor, "list").json()["pending"] == 0 and op(reader, "list").json()["pending"] == 1
    assert batch_viewers(admin, rid, {**edit, "allow": False}).json()["updated"] == 0
    assert editor.get("/api/conversations").is_success
    disabled = admin.post(
        "/api/admin/switch", json={**target(people["editor"]), "enabled": False}
    ).json()
    assert batch_viewers(admin, rid, {**target(disabled), "allow": True}).status_code == 409


def test_inbox_filters_apply_after_grants_and_before_pagination(app_factory):
    admin, _ = app_factory()
    sid = source(admin)
    reader, _ = member_client(admin, "reader", sources=[sid])
    other = source(admin, "独立")
    submit(admin, other, payload(project="额外项目")).raise_for_status()
    rid = submit(admin, sid, payload(batch_id="first", project="支付日程")).json()["receipt_id"]
    op(reader, "open", receipt_id=rid).raise_for_status()
    for n in range(31):
        submit(admin, sid, payload(batch_id=f"batch-{n}", project="新项目")).raise_for_status()
    used = op(reader, "list", status="used").json()
    assert (
        [x["receipt_id"] for x in used["batches"]] == [rid]
        and used["pending"] == 31
        and used["before"] is None
    )
    assert op(admin, "list", status="used").json()["batches"] == []
    pending = op(reader, "list", status="pending").json()
    assert len(pending["batches"]) == 30 and pending["before"]
    more = op(reader, "list", status="pending", before=pending["before"]).json()
    assert len(more["batches"]) == 1 and more["before"] is None
    assert op(reader, "list", status="pending", query="支付").json()["batches"] == []
    assert op(reader, "list", status="all", query="额外").json()["batches"] == []
    assert op(reader, "list", status="unknown").status_code == 400
