"""工作区写入、证据归属和异常输入的回归用例，全部使用隔离目录。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.services import analysis, permissions
from app.services.workspace_store import WorkspaceStore
from tests.conftest import CHAT_OK, TASK_TABLE, decision_obj, model_response, upload
from tests.test_analysis import analyze, setup_ws


def test_concurrent_tabs_share_one_analysis_and_do_not_block_other_workspaces(app_factory):
    a, model = app_factory([model_response()])
    b, second_model = app_factory([model_response(), model_response()])
    first, other = setup_ws(a)["workspace_id"], setup_ws(b)["workspace_id"]
    entered, release = Event(), Event()
    complete = model.complete

    def slow(messages):
        entered.set()
        assert release.wait(8)
        return complete(messages)

    model.complete = slow
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(analyze, a, first)
        try:
            assert entered.wait(4)
            read = b.get(f"/api/workspaces/{first}")
            duplicate = analyze(b, first)
            assert duplicate.status_code == 409
            assert duplicate.json()["error"]["code"] == "WORKSPACE_BUSY"
            assert not second_model.calls
            assert read.status_code == 200 and read.json()["write_in_progress"]
            assert analyze(b, other).status_code == 200
        finally:
            release.set()
        result = running.result(timeout=4)
    assert result.status_code == 200
    assert analyze(b, first).json()["error"]["code"] == "REVISION_CONFLICT"
    assert len(model.calls) == len(second_model.calls) == 1
    finished = b.get(f"/api/workspaces/{first}").json()
    assert not finished["write_in_progress"] and finished["revision"] == result.json()["revision"]


def test_stale_chat_is_not_attached_to_later_batch(app_factory):
    client, _ = app_factory()
    w = upload(client, task_table=TASK_TABLE).json()

    def attach(rev):
        return client.post(
            "/api/import",
            files={"chat": ("chat.csv", CHAT_OK.encode(), "text/csv")},
            data={"workspace_id": w["workspace_id"], "revision": rev},
        )

    stale = attach(w["revision"] + 1)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    assert attach(w["revision"]).status_code == 200


def test_workspace_rejects_mismatched_file_identity(app_factory, tmp_path):
    client, _ = app_factory()
    wid = setup_ws(client)["workspace_id"]
    store = WorkspaceStore(tmp_path / "data")
    other = store.new_id()
    store.path_for(other).write_bytes(store.path_for(wid).read_bytes())
    with pytest.raises(AppError, match="工作区"):
        store.load(other)
    assert not list(store.workspaces_dir.glob("*.tmp"))


TASK = {"编号": "T-1", "工作项": "导出账单"}


def lead(text):
    return {"来源": "项目负责人", "内容": text}


@pytest.mark.parametrize(
    "text",
    [
        "T-1 已验收？",
        "T-1 验收通过?",
        "T-1 可以验收了。",
        "T-1 验收通过了吗",
        "T-1 等确认，T-2 已验收。",
        "T-1 还在核对。邀请审批已验收。",
        "T-1 如果结果一致，就确认验收通过。",
        "T-1 尚未验收通过。",
        "T-1 预计明天验收完成",
        "T-1 核对中；T-2 验收通过。",
        "T-1 验收通过，对吗？",
    ],
)
def test_only_explicit_approval_for_the_right_task_counts(text):
    assert not permissions.is_acceptance_evidence(lead(text), TASK)


@pytest.mark.parametrize(
    "text",
    [
        "T-1 我确认验收通过。",
        "导出账单已验收。",
        "T-1 两项条件均已核实，我确认验收通过。",
        "T-2 还没验收，T-1 已验收。",
        "T-1 已验收。T-2 还要多久？",
    ],
)
def test_keep_valid_lead_approvals(text):
    assert permissions.is_acceptance_evidence(lead(text), TASK)


@pytest.mark.parametrize(
    "text",
    [
        "T-1 验收条件改成按周核对？",
        "T-1 暂缓，T-2 验收条件改为导出成功。",
        "T-1 未定。邀请审批验收条件改为导出成功。",
        "T-1 如果完成，就批准验收条件改为导出成功。",
    ],
)
def test_criteria_approval_cannot_be_borrowed(text):
    assert not permissions.is_acceptance_criteria_approval(lead(text), TASK)


def test_deferred_correction_does_not_enter_model_history(tmp_path):
    old = {"content": "T-1 仍待核对", "source": "测试", "time": "周一"}
    w = {
        "task_table": {"tasks": [TASK]},
        "history": {
            "quotes": {"M-1": old},
            "decisions": [
                {"id": "K1", "task_id": "T-1", "state": "deferred", "evidence_ids": ["M-1", "M-2"]}
            ],
        },
        "chat": {
            "records": [
                {"编号": "M-1", **lead("未采用的新内容 1")},
                {"编号": "M-2", **lead("未采用的新内容 2")},
            ]
        },
        "current": {},
    }
    payload = analysis.build_analysis_payload(w, [], Settings(data_dir=tmp_path))
    assert payload["related_deferred"][0]["quotes"] == {"M-1": old}
    assert "未采用" not in json.dumps(payload, ensure_ascii=False)


def test_acceptance_must_use_field_evidence_during_analysis(app_factory):
    chat = "编号,时间,来源,内容\nM-1,上午,项目负责人,T-1 已验收。\nM-2,下午,开发,T-1 自测完成。\n"
    proposal = decision_obj(field="当前安排", proposed="已验收", evidence=["M-1", "M-2"])
    proposal["changes"][0]["evidence_ids"] = ["M-2"]
    client, _ = app_factory([model_response([proposal])] * 2)
    w = setup_ws(client, chat=chat)
    r = analyze(client, w["workspace_id"])
    assert r.status_code == 502 and "验收" in r.json()["error"]["message"]


def test_manual_acceptance_cannot_use_another_fields_quote(app_factory):
    chat = "编号,时间,来源,内容\nM-1,上午,项目负责人,T-1 已验收，由李青接手。\nM-2,下午,开发,T-1 自测完成。\n"
    proposal = decision_obj(
        evidence=["M-1", "M-2"],
        changes=[
            {"field": "责任人", "proposed": "李青", "evidence_ids": ["M-1"]},
            {"field": "当前安排", "proposed": "自测完成", "evidence_ids": ["M-2"]},
        ],
    )
    client, _ = app_factory([model_response([proposal])])
    wid = setup_ws(client, chat=chat)["workspace_id"]
    r = analyze(client, wid)
    assert r.status_code == 200
    res = client.post(
        "/api/decisions",
        json={
            "workspace_id": wid,
            "revision": r.json()["revision"],
            "decision_id": "K1",
            "action": "modify",
            "changes": {"责任人": "李青", "当前安排": "已验收"},
            "reason": "跨字段引用测试",
            "confirm_acceptance": True,
        },
    )
    assert res.status_code == 400 and "验收" in res.json()["error"]["message"]
    assert client.get(f"/api/workspaces/{wid}").json()["tasks"][0]["当前安排"] == "开发中"


def test_field_only_approval_is_visible_and_confirmable(app_factory):
    chat = "编号,时间,来源,内容\nM-1,上午,项目负责人,T-1 已验收。\nM-2,下午,开发,T-1 自测完成。\n"
    proposal = decision_obj(field="当前安排", proposed="已验收", evidence=["M-2"])
    proposal["changes"][0]["evidence_ids"] = ["M-1"]
    client, _ = app_factory([model_response([proposal])] * 2)
    wid = setup_ws(client, chat=chat)["workspace_id"]
    r = analyze(client, wid)
    assert r.status_code == 200
    assert "M-1" in r.json()["preview"]["decisions"][0]["evidence_ids"]
    assert (
        client.post(
            "/api/decisions",
            json={
                "workspace_id": wid,
                "revision": r.json()["revision"],
                "decision_id": "K1",
                "action": "confirm",
                "confirm_acceptance": True,
            },
        ).status_code
        == 200
    )


def test_csv_quotes_are_strict_and_large_valid_fields_within_limit_can_reopen(app_factory):
    client, _ = app_factory()
    big = TASK_TABLE.replace("开发中", "续" * 140_000)
    assert upload(client, task_table=big).status_code == 200
    broken = '编号,时间,来源,内容\nM-1,今天,开发,"未闭合的引号\nM-2,今天,开发,另一条'
    res = upload(client, task_table=TASK_TABLE, chat=broken)
    assert res.status_code == 400 and res.json()["error"]["code"] == "INVALID_CSV"


def test_statistics_keep_original_counts_after_export_and_continue(app_factory):
    client, model = app_factory([model_response()])
    chat = CHAT_OK + CHAT_OK.splitlines()[1] + "\n"
    wid = setup_ws(client, chat=chat)["workspace_id"]

    def submit(endpoint, revision):
        response = client.post("/api/" + endpoint, json={"workspace_id": wid, "revision": revision})
        assert response.status_code == 200
        return response.json()

    before = submit("analyze", 1)
    after = submit("export", before["revision"])
    for p in (before["preview"], after["preview"], client.get("/api/workspaces/" + wid).json()):
        assert p["seen_duplicate_count"] == 0 and p["new_record_count"] == 2
        assert p["ai_summary"]["skipped_duplicate_count"] == 1
        assert p["metrics"]["current_batch"]["duplicate_skipped"] == 1
    next_batch = submit("continue", after["revision"])
    assert next_batch["metrics"]["history_batches"][-1]["duplicate_skipped"] == 1
    reloaded = upload(client, chat=chat, workspace_id=wid).json()
    assert reloaded["seen_duplicate_count"] == 2 and reloaded["new_record_count"] == 0
    assert submit("analyze", reloaded["revision"])["skipped"] and len(model.calls) == 1


def test_multiple_distinct_deferred_versions_round_trip_independently(app_factory):
    client, model = app_factory([model_response()])
    w = setup_ws(client)
    wid = w["workspace_id"]

    def post(endpoint, w, **extra):
        response = client.post(
            "/api/" + endpoint, json={"workspace_id": wid, "revision": w["revision"], **extra}
        )
        assert response.status_code == 200, response.json().get("error")
        return response.json()

    w = post("analyze", w)
    versions = []
    for label in ("第一次更正", "又一次更正"):
        w = post("continue", post("export", w))
        chat = "编号,时间,来源,内容\nM-1,今天,开发,T-1 " + label + "\n"
        w = upload(client, chat=chat, workspace_id=wid).json()
        versions.append(w["changed_records"][0]["evidence_key"])
        w = post(
            "analyze", w, correction_decisions=[{"record_id": "M-1", "action": "defer", "reason": label}]
        )
        assert w["skipped"]
    export = post("export", w)
    again = upload(client, task_table=export["files"]["task_table"]["content"], chat=chat)
    assert again.status_code == 200, again.json().get("error")
    again = again.json()
    assert [c["evidence_key"] for c in again["deferred_corrections"]] == versions
    assert again["evidence_keys"]["M-1"] == versions[-1]
    assert again["history"]["quotes"][versions[0]]["content"] == "T-1 第一次更正"
    assert again["history"]["quotes"][versions[1]]["content"] == "T-1 又一次更正"
    continued = post("continue", export)
    assert [c["evidence_key"] for c in continued["deferred_corrections"]] == versions
    assert len(model.calls) == 1


def test_invalid_model_cost_is_unknown_without_blocking_recovery(app_factory):
    client, model = app_factory([model_response()])
    model.cost = float("nan")
    wid = setup_ws(client)["workspace_id"]
    result = analyze(client, wid)
    assert result.status_code == 200
    assert client.get(f"/api/workspaces/{wid}").json()["analysis"]["cost"] is None


@pytest.mark.parametrize(
    "text",
    [
        "T-1 请确认验收。",
        "T-1 请确认验收条件改为金额一致。",
        "T-1 争取明天通过验收。",
        "T-1 有望验收通过。",
        "T-1 还在核对，T-10-A 已验收。",
        "T-1-A 已验收。",
        "T-1 要验收通过才能上线。",
        "T-1 需要你确认，验收通过吗？",
        "T-1 拟通过验收。",
    ],
)
def test_instructions_unknown_task_suffix_and_plans_are_not_approval(text):
    assert not permissions.is_acceptance_evidence(lead(text), TASK)
    assert not permissions.is_acceptance_criteria_approval(lead(text), TASK)


def test_task_id_with_suffix_matches_whole_id_only():
    other = {**TASK, "编号": "T-1-A", "工作项": "账单检查"}
    assert permissions.is_acceptance_evidence(lead("T-1-A 我确认验收通过。"), other, [TASK, other])
    assert not permissions.is_acceptance_evidence(lead("T-1-A 已验收。"), TASK, [TASK, other])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("已验收，下周怎么安排？", True),
        ("已验收，如果有问题请反馈。", True),
        ("确认验收通过，是否已经通知客户？", True),
        ("是否已验收？", False),
        ("我已验收，对吗？", False),
        ("如果核实无误，就确认验收通过。", False),
        ("还未通过验收，等客户回复。", False),
    ],
)
def test_question_about_a_later_step_must_not_bypass_confirmation(text, expected):
    assert permissions.contains_acceptance_claim(text) is expected


def test_model_explicit_acceptance_flag_enforced_even_for_unusual_wording(app_factory):
    chat = "编号,时间,来源,内容\nM-1,今天,项目负责人,T-1 已验收。\n"
    d = decision_obj(field="当前安排", proposed="负责人已签收结项", acceptance_claim=True)
    client, _ = app_factory([model_response([d])])
    wid = setup_ws(client, chat=chat)["workspace_id"]
    r = analyze(client, wid)
    assert r.status_code == 200
    payload = {
        "workspace_id": wid,
        "revision": r.json()["revision"],
        "decision_id": "K1",
        "action": "confirm",
    }
    denied = client.post("/api/decisions", json=payload)
    assert denied.status_code == 400 and denied.json()["error"]["code"] == "ACCEPTANCE_CONFIRMATION_REQUIRED"
    assert client.post("/api/decisions", json={**payload, "confirm_acceptance": True}).status_code == 200


def test_call_limit_and_upstream_numbers_are_bounded(app_factory, monkeypatch):
    from app.core.config import load_settings

    monkeypatch.setenv("MAX_MODEL_CALLS_PER_ANALYSIS", "5000")
    monkeypatch.setenv("MODEL_TIMEOUT_SECONDS", "inf")
    client, model = app_factory(["{}", "{}", model_response()], max_model_calls=30)
    wid = setup_ws(client)["workspace_id"]
    result = analyze(client, wid)
    assert result.status_code == 502 and len(model.calls) == 2
    assert load_settings().max_model_calls == 2
    assert 0 < load_settings().model_timeout_seconds < float("inf")


def test_overflowing_cost_on_retry_still_saves_result(app_factory):
    client, model = app_factory(["invalid", model_response()])
    model.cost = 1e308
    wid = setup_ws(client)["workspace_id"]
    r = analyze(client, wid)
    assert r.status_code == 200
    saved = client.get(f"/api/workspaces/{wid}").json()
    assert saved["analysis"]["cost"] is None and saved["analysis"]["calls"] == 2


@pytest.mark.parametrize(
    "invalid",
    [
        '{"fields":' + "9" * 6000 + "}",
        '{"fields":' + "[" * 2000 + "]" * 2000 + "}",
    ],
)
def test_unparseable_model_json_takes_the_single_validation_retry(app_factory, invalid):
    client, model = app_factory([invalid, model_response()])
    wid = setup_ws(client)["workspace_id"]
    r = analyze(client, wid)
    assert r.status_code == 200 and len(model.calls) == 2


def test_closure_references_only_real_quote_versions():
    from app.services.workspace import known_evidence_ids

    ws = {
        "history": {"quotes": {}},
        "current": {"evidence_keys": {"M-1": "M-1@012345678901"}},
        "chat": {"records": [{"编号": "M-1", "来源": "开发", "时间": "今天", "内容": "更正版"}]},
    }
    assert known_evidence_ids(ws) == {"M-1@012345678901"}
    ws["history"]["quotes"]["M-1"] = {"time": "昨天", "source": "开发", "content": "首版"}
    assert known_evidence_ids(ws) == {"M-1", "M-1@012345678901"}


def test_confirm_modify_defer_survive_export_restart_and_reimport(app_factory, tmp_path):
    import csv
    from io import StringIO

    chat = (
        CHAT_OK
        + "M-3,今天,开发,T-1 账单已自测，金额由客服复核。\n"
        + "M-4,今天,开发,T-3 旧链接检查先排在周五。\n"
    )
    handoff = decision_obj(proposed="周宁")
    handoff["changes"].append({"field": "截止日", "proposed": "9 月 19 日"})
    proposals = [
        handoff,
        decision_obj(field="当前安排", proposed="已自测", evidence=["M-3"]),
        decision_obj(task_id="T-3", field="截止日", proposed="周五", evidence=["M-4"]),
    ]
    client, model = app_factory([model_response(proposals)])
    data = setup_ws(client, chat=chat)
    wid = data["workspace_id"]
    original = {t["编号"]: t for t in data["tasks"]}

    def submit(endpoint, revision, **payload):
        response = client.post(
            "/api/" + endpoint, json={"workspace_id": wid, "revision": revision, **payload}
        )
        assert response.status_code == 200, response.json().get("error")
        return response.json()

    r = submit("analyze", data["revision"])
    assert r["preview"]["tasks"] == data["tasks"]
    r = submit("decisions", r["revision"], decision_id="K1", action="confirm")
    r = submit(
        "decisions",
        r["revision"],
        decision_id="K2",
        action="modify",
        changes={"当前安排": "账单已自测，金额等客服复核"},
        reason="只记录已完成的自测",
    )
    assert not r["preview"]["can_export"]
    r = submit("decisions", r["revision"], decision_id="K3", action="defer", reason="待核实历史链接")
    assert r["preview"]["can_export"]
    exported = submit("export", r["revision"])
    table = exported["files"]["task_table"]["content"]
    rows = list(csv.DictReader(StringIO(table.lstrip("\ufeff"))))
    assert len(rows) == 4 and all(len(row) == 7 for row in rows)
    assert "待核实历史链接" in exported["files"]["change_note"]["content"]
    expected = {"责任人": "周宁", "截止日": "9 月 19 日", "当前安排": "账单已自测，金额等客服复核"}
    for row in rows:
        values = {k: v for k, v in row.items() if k != "核对记录"}
        assert values == {**original[row["编号"]], **(expected if row["编号"] == "T-1" else {})}
    assert len(model.calls) == 1
    restored, second_model = app_factory([])
    after = restored.get("/api/workspaces/" + wid).json()
    assert after["tasks"] == exported["preview"]["tasks"]
    counts = after["metrics"]["current_batch"]
    assert {k: counts[k] for k in ("changed_fields", "direct_adopted", "modified", "deferred")} == {
        "changed_fields": 3,
        "direct_adopted": 1,
        "modified": 1,
        "deferred": 1,
    }
    reloaded = setup_ws(restored, table=table, chat=chat)
    assert reloaded["tasks"] == after["tasks"]
    assert reloaded["history"]["deferred"][0]["reason"] == "待核实历史链接"
    assert analyze(restored, reloaded["workspace_id"]).json()["skipped"] and not second_model.calls
    for audit_file in (tmp_path / "data").rglob("*.jsonl"):
        log = audit_file.read_text()
        assert "待核实历史链接" not in log and "只记录已完成的自测" not in log


@pytest.mark.parametrize(
    ("refs", "accepted"),
    [
        (["N-1"], True),
        (["M-1", "N-1"], True),
        (["M-1"], False),
        (["M-1", "N-2"], False),
        (["N-2"], False),
        (["N-1", "M-2"], False),
    ],
)
def test_finish_suggestion_needs_new_evidence_for_the_same_action(app_factory, refs, accepted):
    old = model_response(
        actions=[
            {
                "task_id": "T-1",
                "summary": "客服提供跨页样本",
                "owner": "客服",
                "due": "未定",
                "evidence_ids": ["M-1"],
                "reason": "等待样本",
            }
        ]
    )
    update = model_response(
        action_updates=[
            {"action_id": "F1", "resolution": "材料已收到", "evidence_ids": refs, "reason": "材料已到位"}
        ]
    )
    client, _ = app_factory([old, update], max_model_calls=1)
    earlier = "编号,时间,来源,内容\nM-1,昨天,项目负责人,T-1 请客服提供跨页样本。\nM-2,昨天,项目负责人,T-2 请补材料。\n"
    wid = setup_ws(client, chat=earlier)["workspace_id"]
    current = analyze(client, wid)
    assert current.status_code == 200
    for path in ("export", "continue"):
        current = client.post(
            "/api/" + path, json={"workspace_id": wid, "revision": current.json()["revision"]}
        )
        assert current.status_code == 200
    incoming = "编号,时间,来源,内容\nN-1,今天,客服,T-1 跨页样本已收到。\nN-2,今天,客服,T-2 审批材料已收到。\n"
    batch = upload(client, chat=incoming, workspace_id=wid).json()
    outcome = analyze(client, wid, batch["revision"])
    assert outcome.status_code == (200 if accepted else 502)
    result = client.get("/api/workspaces/" + wid).json()
    assert result["actions"][0]["state"] == "open"
    if accepted:
        assert result["action_suggestions"][0]["evidence_ids"] == refs
    else:
        assert not result["action_suggestions"]
