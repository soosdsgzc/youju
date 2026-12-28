from __future__ import annotations

from tests.conftest import CHAT_OK, TASK_TABLE, model_response, upload

DECISION_CHAT = CHAT_OK + (
    "M-3,9 月 16 日 11:00,客服,T-3 旧链接核查完成，当前安排可写为已完成核查。\n"
    "M-4,9 月 16 日 11:30,项目负责人,T-4 费用查看进入排期，当前安排可写为排期中。\n"
)


FOUR_DECISIONS = model_response(
    decisions=[
        {
            "task_id": "T-1",
            "summary": "交接并改期",
            "changes": [
                {"field": "责任人", "proposed": "周宁"},
                {"field": "截止日", "proposed": "9 月 19 日"},
            ],
            "evidence_ids": ["M-1"],
            "reason": "项目负责人明确交接并改期。",
        },
        {
            "task_id": "T-2",
            "summary": "排期推进",
            "changes": [{"field": "当前安排", "proposed": "开发中"}],
            "evidence_ids": ["M-2"],
            "reason": "聊天里提到本周希望上线。",
        },
        {
            "task_id": "T-3",
            "summary": "核查进展",
            "changes": [{"field": "当前安排", "proposed": "已完成核查"}],
            "evidence_ids": ["M-3"],
            "reason": "依据 M-3。",
        },
        {
            "task_id": "T-4",
            "summary": "费用需求排期",
            "changes": [{"field": "当前安排", "proposed": "排期中"}],
            "evidence_ids": ["M-4"],
            "reason": "依据 M-4。",
        },
    ]
)


def setup_analyzed(app_factory, response, chat=DECISION_CHAT, **overrides):
    client, fake = app_factory([response], max_model_calls=1, **overrides)
    ws = upload(client, task_table=TASK_TABLE, chat=chat).json()
    r = client.post(
        "/api/analyze",
        json={"workspace_id": ws["workspace_id"], "revision": ws["revision"]},
    )
    assert r.status_code == 200, r.text
    return client, r.json(), fake


def decide(client, workspace_id, revision, decision_id, action, **extra):
    payload = {
        "workspace_id": workspace_id,
        "revision": revision,
        "decision_id": decision_id,
        "action": action,
    }
    payload.update(extra)
    return client.post("/api/decisions", json=payload)


def test_confirm_modify_reject_defer_undo(app_factory):
    client, data, _ = setup_analyzed(app_factory, FOUR_DECISIONS)
    ws = data["workspace_id"]
    rev = data["revision"]

    # 确认 K1：两个字段一起生效
    r = decide(client, ws, rev, "K1", "confirm")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K1")
    assert dec["state"] == "confirmed"
    assert [c["after"] for c in dec["changes"]] == ["周宁", "9 月 19 日"]
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-1"]["责任人"] == "周宁"
    assert tasks["T-1"]["截止日"] == "9 月 19 日"
    assert tasks["T-1"]["验收条件"] == "跨页导出无遗漏，总额可核对"
    assert out["preview"]["counts"]["confirmed"] == 1

    # 重复确认已确认的决定 → 状态错误
    r = decide(client, ws, rev, "K1", "confirm")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_DECISION_STATE"

    # 修改后确认 K2：必须整组字段 + 理由
    r = decide(client, ws, rev, "K2", "modify", changes={"当前安排": "人工改写后的安排"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "REASON_REQUIRED"

    r = decide(client, ws, rev, "K2", "modify", changes={}, reason="人工核对后修改")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_CHANGES"

    r = decide(client, ws, rev, "K2", "modify", changes={"当前安排": "人工改写后的安排"}, reason="人工核对后修改")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K2")
    assert dec["state"] == "modified"
    assert dec["changes"][0]["proposed"] == "开发中"
    assert dec["changes"][0]["after"] == "人工改写后的安排"
    assert dec["edited"] == {"当前安排": "人工改写后的安排"}
    assert dec["reason"] == "人工核对后修改"
    assert dec["ai_reason"] == "聊天里提到本周希望上线。"
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-2"]["当前安排"] == "人工改写后的安排"

    # 否决 K3：必须填理由，不改变预览
    r = decide(client, ws, rev, "K3", "reject")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "REASON_REQUIRED"

    r = decide(client, ws, rev, "K3", "reject", reason="依据不足，保留原安排")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K3")
    assert dec["state"] == "rejected"
    assert dec["changes"][0]["after"] == "等待核查"
    assert dec["reason"] == "依据不足，保留原安排"
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-3"]["当前安排"] == "等待核查"

    # 暂缓 K4：必须填理由
    r = decide(client, ws, rev, "K4", "defer")
    assert r.status_code == 400
    r = decide(client, ws, rev, "K4", "defer", reason="等下周预算会后再确认")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K4")
    assert dec["state"] == "deferred"
    assert dec["changes"][0]["after"] == "待需求确认"
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-4"]["当前安排"] == "待需求确认"
    assert out["preview"]["counts"] == {
        "pending": 0,
        "confirmed": 1,
        "modified": 1,
        "rejected": 1,
        "deferred": 1,
    }

    # 撤销 K1：只回退 K1 的两格，K2 的修改保留
    r = decide(client, ws, rev, "K1", "undo")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K1")
    assert dec["state"] == "pending"
    assert [c["after"] for c in dec["changes"]] == ["林川", "9 月 18 日"]
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-1"]["责任人"] == "林川"
    assert tasks["T-1"]["截止日"] == "9 月 18 日"
    assert tasks["T-2"]["当前安排"] == "人工改写后的安排"

    # 撤销待处理决定 → 无效
    r = decide(client, ws, rev, "K1", "undo")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_DECISION_STATE"


def test_decision_errors(app_factory):
    client, data, _ = setup_analyzed(app_factory, FOUR_DECISIONS)
    ws = data["workspace_id"]
    rev = data["revision"]

    r = decide(client, ws, rev + 50, "K1", "confirm")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "REVISION_CONFLICT"

    r = decide(client, ws, rev, "K999", "confirm")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "DECISION_NOT_FOUND"

    # 修改 K1 的整组字段时缺一个字段
    r = decide(client, ws, rev, "K1", "modify", changes={"责任人": "乐安"}, reason="只改责任人")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_CHANGES"
    assert "截止日" in r.json()["error"]["message"]

    r = decide(client, ws, rev, "K1", "modify", changes={"责任人": "  ", "截止日": "9 月 20 日"}, reason="x")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_CHANGES"


def test_field_conflict_rejected(app_factory):
    client, data, _ = setup_analyzed(app_factory, FOUR_DECISIONS)
    ws = data["workspace_id"]
    rev = data["revision"]
    # 直接往持久化工作区里塞一条已确认的同字段决定，模拟并发确认冲突
    store = client.app.state.store
    workspace = store.load(ws)
    workspace["current"]["decisions"].append(
        {
            "id": "K99",
            "task_id": "T-1",
            "state": "confirmed",
            "summary": "另一条决定已改责任人",
            "evidence_ids": ["M-1"],
            "changes": [
                {"field": "责任人", "before": "林川", "proposed": "乐安", "after": "乐安"}
            ],
            "reason": "先前已确认",
            "ai_reason": "先前已确认",
            "origin": "current",
        }
    )
    store.save(workspace)
    r = decide(client, ws, rev, "K1", "confirm")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "FIELD_CONFLICT"
    assert "K99" in r.json()["error"]["message"]


def test_acceptance_confirmation_and_evidence_required(app_factory):
    chat = CHAT_OK + "M-3,9 月 16 日 11:00,项目负责人,T-1 两项验收条件都已核实，我确认验收通过。\n"
    response = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "记录验收通过",
                "changes": [{"field": "验收条件", "proposed": "已验收"}],
                "evidence_ids": ["M-3"],
                "reason": "项目负责人明确验收通过。",
                "acceptance_claim": True,
            }
        ],
        unchanged=[{"task_id": "T-2", "reason": "销售希望不算安排", "evidence_ids": ["M-2"]}],
    )
    client, data, _ = setup_analyzed(app_factory, response, chat=chat)
    ws = data["workspace_id"]
    rev = data["revision"]
    assert data["preview"]["decisions"][0]["requires_acceptance_confirmation"] is True

    r = decide(client, ws, rev, "K1", "confirm")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "ACCEPTANCE_CONFIRMATION_REQUIRED"
    assert client.get(f"/api/workspaces/{ws}").json()["revision"] == rev

    r = decide(client, ws, rev, "K1", "confirm", confirm_acceptance=True)
    assert r.status_code == 200, r.text
    out = r.json()
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K1")
    assert dec["state"] == "confirmed"
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-1"]["验收条件"] == "已验收"


def test_manual_edit_to_acceptance_requires_evidence_and_confirmation(app_factory):
    # 模型只建议改当前安排，依据不含负责人验收原话；人工把它改成「已验收」应被拒绝
    response = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "进展更新",
                "changes": [{"field": "当前安排", "proposed": "自测通过"}],
                "evidence_ids": ["M-1"],
                "reason": "依据 M-1。",
            }
        ],
        unchanged=[{"task_id": "T-2", "reason": "无变化", "evidence_ids": ["M-2"]}],
    )
    client, data, _ = setup_analyzed(app_factory, response)
    ws = data["workspace_id"]
    rev = data["revision"]

    r = decide(client, ws, rev, "K1", "modify", changes={"当前安排": "已验收"}, reason="人工标记验收")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "ACCEPTANCE_EVIDENCE_MISSING"

    # 有负责人验收原话时，修改后确认仍须显式 confirm_acceptance
    chat = CHAT_OK + "M-3,9 月 16 日 11:00,项目负责人,T-1 我确认验收通过。\n"
    response2 = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "进展更新",
                "changes": [{"field": "当前安排", "proposed": "自测通过"}],
                "evidence_ids": ["M-3"],
                "reason": "依据 M-3。",
            }
        ],
        unchanged=[{"task_id": "T-2", "reason": "无变化", "evidence_ids": ["M-2"]}],
    )
    client2, data2, _ = setup_analyzed(app_factory, response2, chat=chat)
    ws2 = data2["workspace_id"]
    rev2 = data2["revision"]
    r = decide(client2, ws2, rev2, "K1", "modify", changes={"当前安排": "已验收"}, reason="人工标记验收")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "ACCEPTANCE_CONFIRMATION_REQUIRED"

    r = decide(
        client2,
        ws2,
        rev2,
        "K1",
        "modify",
        changes={"当前安排": "已验收"},
        reason="人工标记验收",
        confirm_acceptance=True,
    )
    assert r.status_code == 200, r.text
    out = r.json()
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K1")
    assert dec["state"] == "modified"
    assert dec["changes"][0]["after"] == "已验收"
    tasks = {t["编号"]: t for t in out["preview"]["tasks"]}
    assert tasks["T-1"]["当前安排"] == "已验收"
