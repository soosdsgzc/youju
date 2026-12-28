from __future__ import annotations

import json
from pathlib import Path

from app.core.errors import AppError
from app.services import permissions
from tests.conftest import CHAT_OK, TASK_TABLE, model_response, upload

W_TABLE = (
    "编号,工作项,责任人,当前安排,截止日,验收条件\n"
    "W-01,全部导出,林川,开发中,9 月 18 日,支持导出全部账单\n"
    "W-02,邀请审批,周宁,本期不做,未定,未定\n"
    "W-03,旧链接核查,周宁,等待核查,9 月 16 日,确认影响范围\n"
    "W-04,按项目查看费用,林川,待需求确认,未定,明确统计口径\n"
)


def post(client, path, wsid, revision, **extra):
    body = {"workspace_id": wsid, "revision": revision}
    body.update(extra)
    return client.post(path, json=body)


def analyze(client, ws, revision=None, **extra):
    if isinstance(ws, dict):
        return post(
            client,
            "/api/analyze",
            ws["workspace_id"],
            ws.get("revision") if revision is None else revision,
            **extra,
        )
    return post(client, "/api/analyze", ws, revision, **extra)


def make(client, chat, table=W_TABLE):
    r = upload(client, task_table=table, chat=chat)
    assert r.status_code == 200, r.text
    return r.json()


def run_analyze(client, ws, **extra):
    r = analyze(client, ws, **extra)
    assert r.status_code == 200, r.text
    return r.json()


def test_acceptance_semantics_classifier_and_same_task_evidence():
    true_cases = [
        "已验收",
        "已通过验收",
        "验收合格",
        "负责人确认验收通过",
        "W-01 两项验收条件都已核实，我确认验收通过。请把当前安排改为已验收。",
        "请把当前安排改为已验收",
    ]
    false_cases = [
        "尚未验收通过",
        "还没验收",
        "待验收",
        "是否验收通过？",
        "等验收通过后再更新",
        "如果验收通过就上线",
        "验收通过后通知客户",
        "需要负责人验收通过",
        "验收不通过",
        "未通过验收",
        "自测通过",
        "客服已核查完成，结果已提交",
    ]
    for text in true_cases:
        assert permissions.contains_acceptance_claim(text), text
    for text in false_cases:
        assert not permissions.contains_acceptance_claim(text), text

    task = {"编号": "W-01", "工作项": "全部导出"}
    assert permissions.is_acceptance_evidence(
        {"来源": "项目负责人", "内容": "W-01 我确认验收通过。"}, task
    )
    assert not permissions.is_acceptance_evidence(
        {"来源": "开发", "内容": "W-01 自测通过。"}, task
    )
    assert not permissions.is_acceptance_evidence(
        {"来源": "项目负责人", "内容": "W-01 是否验收通过？"}, task
    )
    assert not permissions.is_acceptance_evidence(
        {"来源": "项目负责人", "内容": "W-01 等验收通过后再更新。"}, task
    )
    assert not permissions.is_acceptance_evidence(
        {"来源": "项目负责人", "内容": "W-01 如果验收通过就上线。"}, task
    )
    assert not permissions.is_acceptance_evidence(
        {"来源": "项目负责人", "内容": "W-01 尚未验收通过。"}, task
    )
    assert not permissions.is_acceptance_evidence(
        {"来源": "项目负责人", "内容": "W-02 我确认验收通过。"}, task
    )


def test_progress_negation_saves_and_unbacked_acceptance_rejected(app_factory):
    chat = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,开发,W-01 全部导出已开发完成，自测通过，尚未验收通过。\n"
    )
    progress = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "记录开发进展与未验收状态",
                "changes": [{"field": "当前安排", "proposed": "开发完成，自测通过，尚未验收通过"}],
                "evidence_ids": ["M-1"],
                "reason": "开发只说了自测通过且尚未验收。",
            }
        ]
    )
    client, fake = app_factory([progress], max_model_calls=1)
    ws = make(client, chat)
    r = analyze(client, ws)
    assert r.status_code == 200, r.text
    data = r.json()
    dec = data["preview"]["decisions"][0]
    assert not dec.get("requires_acceptance_confirmation")
    assert not dec.get("acceptance_claim")
    r = post(client, "/api/decisions", ws["workspace_id"], data["revision"], decision_id="K1", action="confirm")
    assert r.status_code == 200, r.text
    out = r.json()
    task = next(t for t in out["preview"]["tasks"] if t["编号"] == "W-01")
    assert task["当前安排"] == "开发完成，自测通过，尚未验收通过"

    bad_cases = [
        (
            "W-01 自测通过，开发说已经做完。",
            "开发",
            "已验收",
        ),
        (
            "W-01 是否验收通过？",
            "项目负责人",
            "已通过验收",
        ),
        (
            "W-01 等验收通过后再更新当前安排。",
            "项目负责人",
            "验收合格",
        ),
        (
            "W-01 如果验收通过就发布。",
            "项目负责人",
            "验收通过",
        ),
        (
            "W-01 尚未验收通过。",
            "项目负责人",
            "已验收",
        ),
        (
            "W-02 我确认验收通过。",
            "项目负责人",
            "已验收",
        ),
    ]
    for idx, (content, source, proposed) in enumerate(bad_cases):
        bad_chat = f"编号,时间,来源,内容\nM-1,9 月 16 日 09:00,{source},{content}\n"
        bad_resp = model_response(
            decisions=[
                {
                    "task_id": "W-01",
                    "summary": f"写入验收结论 {idx}",
                    "changes": [{"field": "当前安排", "proposed": proposed}],
                    "evidence_ids": ["M-1"],
                    "reason": "测试缺少有效验收依据。",
                }
            ]
        )
        c2, _ = app_factory([bad_resp], max_model_calls=1)
        w2 = make(c2, bad_chat)
        rr = analyze(c2, w2)
        assert rr.status_code == 502, (idx, rr.text)
        assert rr.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
        if proposed != "已验收" or "W-02" not in content:
            assert "验收" in rr.json()["error"]["message"]

    valid_chat = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,项目负责人,W-01 两项验收条件都已核实，我确认验收通过。请把当前安排改为已验收。\n"
    )
    valid_resp = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "记录负责人验收",
                "changes": [{"field": "当前安排", "proposed": "已验收"}],
                "evidence_ids": ["M-1"],
                "reason": "项目负责人明确验收。",
            }
        ]
    )
    c3, _ = app_factory([valid_resp], max_model_calls=1)
    w3 = make(c3, valid_chat)
    rr = analyze(c3, w3)
    assert rr.status_code == 200, rr.text
    d3 = rr.json()
    k = d3["preview"]["decisions"][0]
    assert k["requires_acceptance_confirmation"] is True
    rr = post(client=c3, path="/api/decisions", wsid=w3["workspace_id"], revision=d3["revision"], decision_id="K1", action="confirm")
    assert rr.status_code == 400
    assert rr.json()["error"]["code"] == "ACCEPTANCE_CONFIRMATION_REQUIRED"
    rr = post(
        client=c3,
        path="/api/decisions",
        wsid=w3["workspace_id"],
        revision=d3["revision"],
        decision_id="K1",
        action="confirm",
        confirm_acceptance=True,
    )
    assert rr.status_code == 200, rr.text
    assert next(t for t in rr.json()["preview"]["tasks"] if t["编号"] == "W-01")["当前安排"] == "已验收"


def test_manual_modify_acceptance_guard_and_final_summary_consistency(app_factory):
    chat = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,开发,W-01 开发完成，自测通过，还没有验收。\n"
    )
    response = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "开发进展更新",
                "changes": [{"field": "当前安排", "proposed": "开发完成，自测通过，待验收"}],
                "evidence_ids": ["M-1"],
                "reason": "开发自测通过。",
            }
        ]
    )
    client, _ = app_factory([response], max_model_calls=1)
    ws = make(client, chat)
    data = run_analyze(client, ws)
    rev = data["revision"]
    wsid = ws["workspace_id"]
    r = post(
        client,
        "/api/decisions",
        wsid,
        rev,
        decision_id="K1",
        action="modify",
        changes={"当前安排": "已验收"},
        reason="手工改为已验收",
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "ACCEPTANCE_EVIDENCE_MISSING"
    assert "W-01" in r.json()["error"]["message"]
    assert "未修改任务表" in r.json()["error"]["message"]

    r = post(
        client,
        "/api/decisions",
        wsid,
        rev,
        decision_id="K1",
        action="modify",
        changes={"当前安排": "尚未验收通过"},
        reason="按真实进展记录，验收未完成",
    )
    assert r.status_code == 200, r.text
    out = r.json()
    dec = next(d for d in out["preview"]["decisions"] if d["id"] == "K1")
    assert dec["state"] == "modified"
    assert dec["summary"] == "开发进展更新"
    assert dec["final_summary"] and dec["final_summary"] != dec["summary"]
    assert "尚未验收通过" in dec["final_summary"]
    rev = out["revision"]

    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    md = exp["files"]["change_note"]["content"]
    assert f"修改后确认：{dec['final_summary']}" in md
    assert "对照记录（AI 原建议，仅供核对）：开发进展更新" in md
    # 结论标题不能再用原建议标题
    heading_line = next(line for line in md.splitlines() if line.startswith("**W-01"))
    assert "开发进展更新" not in heading_line
    assert "尚未验收通过" in heading_line


def test_unmentioned_task_is_preserved_without_blocking_batch(app_factory):
    table = (
        "编号,工作项,责任人,当前安排,截止日,验收条件\n"
        "K-27,账单导出,林川,开发中,9 月 18 日,全部导出\n"
        "K-83,审批提醒,周宁,待处理,未定,待定\n"
    )
    chat = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,项目负责人,K-27 改由周宁接手，交付日调整到 9 月 19 日。\n"
    )
    response = model_response(
        decisions=[
            {
                "task_id": "K-27",
                "summary": "K-27 交接改期",
                "changes": [
                    {"field": "责任人", "proposed": "周宁"},
                    {"field": "截止日", "proposed": "9 月 19 日"},
                ],
                "evidence_ids": ["M-1"],
                "reason": "负责人明确交接。",
            }
        ],
        unchanged=[{"task_id": "K-83", "reason": "", "evidence_ids": []}],
    )
    client, _ = app_factory([response], max_model_calls=1)
    ws = make(client, chat, table)
    r = analyze(client, ws)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["decisions_added"] == ["K1"]
    summary = data["preview"]["ai_summary"]
    assert "K-83" in summary["unmentioned_task_ids"]
    assert "K-27" not in summary["unmentioned_task_ids"]
    r = post(
        client,
        "/api/decisions",
        ws["workspace_id"],
        data["revision"],
        decision_id="K1",
        action="confirm",
    )
    assert r.status_code == 200, r.text
    tasks = {t["编号"]: t for t in r.json()["preview"]["tasks"]}
    assert tasks["K-27"]["责任人"] == "周宁"
    assert tasks["K-27"]["截止日"] == "9 月 19 日"
    assert tasks["K-83"]["责任人"] == "周宁"
    assert tasks["K-83"]["当前安排"] == "待处理"

    # 明确提到“保持安排”时仍需依据
    explicit_chat = chat + "M-2,9 月 16 日 10:00,项目负责人,K-83 的安排保持不变，先继续等通知。\n"
    explicit = model_response(
        unchanged=[{"task_id": "K-83", "reason": "明确要求保持安排", "evidence_ids": []}]
    )
    c2, _ = app_factory([explicit], max_model_calls=1)
    w2 = make(c2, explicit_chat, table)
    rr = analyze(c2, w2)
    assert rr.status_code == 502
    assert rr.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "依据" in rr.json()["error"]["message"]


def test_duplicate_old_messages_skipped_and_c02_w03_review_reminder(app_factory):
    b_chat = (
        "编号,时间,来源,内容\n"
        "B-01,9 月 16 日 09:00,项目负责人,W-01 改由周宁接手，交付日调整到 9 月 19 日。\n"
        "B-02,9 月 16 日 09:10,销售,W-01 我昨晚已经跟客户说应该能赶上。\n"
        "B-03,9 月 16 日 09:20,项目负责人,W-02 本期不做，请销售纠正之前的时间承诺。\n"
        "B-04,9 月 16 日 09:30,项目负责人,W-04 客户丙需要按交付项目查看费用，客户丁的部门核算需求先暂缓。\n"
        "B-05,9 月 16 日 09:40,开发,W-01 全部导出已经做完，自测通过，准备发测试版。\n"
        "B-06,9 月 16 日 09:50,项目负责人,W-03 已知旧链接都已关闭，没有其他受影响链接。\n"
    )
    response_b = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "记录开发进展",
                "changes": [{"field": "当前安排", "proposed": "全部导出开发完成，自测通过，待发送测试版"}],
                "evidence_ids": ["B-05"],
                "reason": "开发自测通过，计划发测试版。",
            }
        ]
    )
    c_txt = "C-02,9 月 17 日 18:00,项目负责人,更正昨天 W-03 的核查结果。复查又发现一条能打开的旧共享链接，已交开发排查。影响范围还要重查，暂时不能确认都已关闭。"
    response_c = model_response(
        risks=[
            {
                "task_id": "W-03",
                "summary": "W-03 复查发现仍有一条能打开的旧共享链接，影响范围需重新排查",
                "evidence_ids": ["C-02"],
                "next_action": "开发排查旧链接，客服重新核查影响范围",
            }
        ]
    )
    client, fake = app_factory([response_b, response_c], max_model_calls=1)
    ws = make(client, b_chat)
    r = analyze(client, ws)
    assert r.status_code == 200, r.text
    data = r.json()
    rev = data["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K1", action="confirm")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    r = post(client, "/api/continue", ws["workspace_id"], r.json()["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    mixed = b_chat + c_txt + "\n"
    r = upload(client, chat=mixed, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["seen_duplicate_count"] == 6
    assert preview["new_record_count"] == 1
    assert preview["changed_records"] == []
    r = analyze(client, preview)
    assert r.status_code == 200, r.text
    out = r.json()
    sent = json.loads(fake.calls[-1][1]["content"])
    assert [rec["编号"] for rec in sent["new_records"]] == ["C-02"]
    assert out["new_record_count"] == 1
    assert out["duplicate_count"] == 6
    risks = [x for x in out["preview"]["risks"] if x["origin"] == "current"]
    assert risks and risks[0]["task_id"] == "W-03"
    assert "重新排查" in risks[0]["summary"]


def test_action_extraction_export_and_cross_batch_close(app_factory):
    table = W_TABLE
    chat_a = (
        "编号,时间,来源,内容\n"
        "A-09,9 月 16 日 09:00,项目负责人,W-01 仍按 9 月 18 日交付，林川负责。客服需要提供一份跨页的核对样本；其他项目先不要挤占这项。\n"
        "A-10,9 月 16 日 10:00,项目负责人,W-01 全部导出做好以后通知我，我来转给客户甲。\n"
    )
    response_a = model_response(
        unchanged=[
            {
                "task_id": "W-01",
                "reason": "负责人要求保留林川负责和 18 日交付，无字段变化。",
                "evidence_ids": ["A-09"],
            }
        ],
        actions=[
            {
                "task_id": "W-01",
                "summary": "客服提供跨页核对样本",
                "owner": "客服",
                "due": "未定",
                "evidence_ids": ["A-09"],
                "reason": "A-09 要求客服提供样本。",
            },
            {
                "task_id": "W-01",
                "summary": "其他项目不得挤占 W-01 排期",
                "owner": "未定",
                "due": "未定",
                "evidence_ids": ["A-09"],
            },
            {
                "task_id": "W-01",
                "summary": "全部导出功能做好后通知客户甲",
                "owner": "未定",
                "due": "未定",
                "evidence_ids": ["A-10"],
            },
        ],
    )
    chat_b = (
        "编号,时间,来源,内容\n"
        "B-03,9 月 17 日 10:00,项目负责人,客户乙的材料已经收到了。请销售纠正之前已经跟客户说的上线时间，本期先不做。\n"
    )
    response_b = model_response(
        actions=[
            {
                "task_id": "W-02",
                "summary": "销售纠正之前对客户的上线时间承诺",
                "owner": "销售",
                "due": "未定",
                "evidence_ids": ["B-03"],
                "reason": "B-03 要求销售纠正此前对客户说的时间。",
            }
        ],
        action_updates=[
            {
                "action_id": "F1",
                "resolution": "客户乙补充的审批材料已收到",
                "evidence_ids": ["B-03"],
                "reason": "B-03 明确材料已经收到。",
            }
        ],
    )
    client, _ = app_factory([response_a, response_b], max_model_calls=1)
    ws = make(client, chat_a, table)
    data = run_analyze(client, ws)
    assert data["actions_added"] == ["F1", "F2", "F3"]
    preview = data["preview"]
    actions = {a["id"]: a for a in preview["actions"]}
    assert actions["F1"]["owner"] == "客服" and actions["F1"]["due"] == "未定"
    assert actions["F2"]["owner"] == "未定"
    assert actions["F3"]["owner"] == "未定"
    assert preview["ai_summary"]["followup_people"] == ["客服"]
    assert preview["ai_summary"]["open_actions"] == 3
    rev = data["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    md = exp["files"]["change_note"]["content"]
    assert "## 跟进动作" in md
    for text in ("客服提供跨页核对样本", "其他项目不得挤占 W-01 排期", "全部导出功能做好后通知客户甲"):
        assert text in md
    assert "客服" in md and "未定" in md
    assert "批次：" in md
    r = post(client, "/api/continue", ws["workspace_id"], exp["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    r = upload(client, chat=chat_b, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    r = analyze(client, r.json())
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    assert out["actions_added"] == ["F4"]
    assert len(out["preview"]["action_suggestions"]) == 1
    suggestion = out["preview"]["action_suggestions"][0]
    assert suggestion["action_id"] == "F1"
    assert suggestion["resolution"] == "客户乙补充的审批材料已收到"
    assert next(a for a in out["preview"]["actions"] if a["id"] == "F1")["state"] == "open"

    # 选择“暂不收起”时只清掉建议，动作仍保留
    r = post(client, "/api/actions/F1/dismiss-suggestion", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["preview"]["action_suggestions"] == []
    assert next(a for a in out["preview"]["actions"] if a["id"] == "F1")["state"] == "open"
    rev = out["revision"]

    # 人确认收起
    r = post(
        client,
        "/api/actions/F1/close",
        ws["workspace_id"],
        rev,
        resolution="客户乙补充的审批材料已收到",
        evidence_ids=["B-03"],
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["action"]["state"] == "closed"
    assert out["action"]["resolution"] == "客户乙补充的审批材料已收到"
    rev = out["revision"]
    actions = {a["id"]: a for a in out["preview"]["actions"]}
    assert actions["F1"]["state"] == "closed"
    assert actions["F4"]["state"] == "open"
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    md = exp["files"]["change_note"]["content"]
    active_section = md.split("## 跟进动作")[1].split("## ")[0]
    assert "客服提供跨页核对样本" not in active_section  # 已收起动作不再作为当前跟进
    assert "销售纠正之前对客户的上线时间承诺" in active_section
    objs = []
    import csv
    import io

    rows = list(csv.reader(io.StringIO(exp["files"]["task_table"]["content"].lstrip("\ufeff"))))
    for row in rows[1:]:
        objs.append(json.loads(row[6]))
    sheet = next(o["sheet"] for o in objs if "sheet" in o)
    sheet_actions = {a["id"]: a for a in sheet["actions"]}
    assert sheet_actions["F1"]["state"] == "closed"
    assert sheet_actions["F1"]["resolution"] == "客户乙补充的审批材料已收到"


def test_action_validation_rejects_unbacked_updates_and_duplicate_suggestions(app_factory):
    chat = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,项目负责人,W-01 全部导出做好以后通知客户甲。\n"
    )
    bad = model_response(
        actions=[{"task_id": "W-01", "summary": "通知客户甲", "evidence_ids": []}]
    )
    client, _ = app_factory([bad], max_model_calls=1)
    ws = make(client, chat)
    r = analyze(client, ws)
    assert r.status_code == 502
    assert "缺少依据编号" in r.json()["error"]["message"]

    bad_update = model_response(
        action_updates=[
            {
                "action_id": "F99",
                "resolution": "已完成",
                "evidence_ids": ["M-1"],
            }
        ]
    )
    client2, _ = app_factory([bad_update], max_model_calls=1)
    ws2 = make(client2, chat)
    r = analyze(client2, ws2)
    assert r.status_code == 502
    assert "F99" in r.json()["error"]["message"]


def test_split_decision_and_unlink_reminder(app_factory):
    chat = (
        "编号,时间,来源,内容\n"
        "B-01,9 月 16 日 09:00,项目负责人,W-01 改由周宁接手，交付日调整到 9 月 19 日。还有全部导出已经做完，自测通过，准备发测试版。\n"
    )
    response = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "交接与开发进展合并建议",
                "changes": [
                    {"field": "责任人", "proposed": "周宁"},
                    {"field": "截止日", "proposed": "9 月 19 日"},
                    {"field": "当前安排", "proposed": "全部导出开发完成，自测通过，待发送测试版"},
                ],
                "evidence_ids": ["B-01"],
                "reason": "负责人明确交接，开发说已完成。",
            }
        ]
    )
    client, _ = app_factory([response], max_model_calls=1)
    ws = make(client, chat)
    data = run_analyze(client, ws)
    rev = data["revision"]
    wsid = ws["workspace_id"]
    # 错误分组校验
    r = post(client, "/api/decisions/K1/split", wsid, rev, groups=[["责任人", "截止日"]])
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_SPLIT"
    r = post(client, "/api/decisions/K1/split", wsid, rev, groups=[["责任人"], ["责任人", "截止日"]])
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_SPLIT"
    r = post(client, "/api/decisions/K1/split", wsid, rev, groups=[["责任人"], ["截止日"]])
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_SPLIT"
    r = post(
        client,
        "/api/decisions/K1/split",
        wsid,
        rev,
        groups=[["责任人", "截止日"], ["当前安排"]],
        reason="交接事项和开发进展不是同一事实",
        summaries=["交接：周宁接手并改期", "进展：开发自测通过，待发送测试版"],
    )
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    decisions = {d["id"]: d for d in out["preview"]["decisions"] if d["origin"] == "current"}
    assert set(decisions) == {"K1", "K2"}
    handoff, progress = decisions["K1"], decisions["K2"]
    assert {c["field"] for c in handoff["changes"]} == {"责任人", "截止日"}
    assert [c["field"] for c in progress["changes"]] == ["当前安排"]
    assert handoff["evidence_ids"] == ["B-01"] and progress["evidence_ids"] == ["B-01"]
    assert progress["split_from"] == "K1"
    assert progress["adjustment_reason"] == "交接事项和开发进展不是同一事实"
    assert handoff["summary"] == "交接：周宁接手并改期"
    assert progress["summary"] == "进展：开发自测通过，待发送测试版"
    assert handoff["reason"] == "负责人明确交接，开发说已完成。"

    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="confirm")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    task = next(t for t in out["preview"]["tasks"] if t["编号"] == "W-01")
    assert task["责任人"] == "周宁" and task["截止日"] == "9 月 19 日"
    assert task["当前安排"] == "开发中"
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="reject", reason="进展单列，稍后再核对")
    assert r.status_code == 200, r.text

    # 已确认的决定不能再拆
    r = post(client, "/api/decisions/K1/split", wsid, r.json()["revision"], groups=[["责任人"], ["截止日"]])
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_DECISION_STATE"


def test_unlink_wrong_reminder_keeps_old_reminder(app_factory):
    table = W_TABLE
    chat_a = (
        "编号,时间,来源,内容\n"
        "A-04,9 月 16 日 09:00,项目负责人,W-04 客户丙希望按交付项目看费用，但先等客户回复再排期。\n"
    )
    resp_a = model_response(
        decisions=[
            {
                "task_id": "W-04",
                "summary": "W-04 新需求待排期",
                "changes": [{"field": "当前安排", "proposed": "待客户确认口径后评估排期"}],
                "evidence_ids": ["A-04"],
                "reason": "客户提出按交付项目查看费用。",
            }
        ]
    )
    chat_b = (
        "编号,时间,来源,内容\n"
        "B-04,9 月 17 日 09:00,项目负责人,W-04 客户丁的部门核算需求继续暂缓，当前安排先保持不动。\n"
    )
    resp_b = model_response(
        decisions=[
            {
                "task_id": "W-04",
                "summary": "W-04 继续暂缓并记录口径",
                "changes": [{"field": "当前安排", "proposed": "客户丁部门核算需求暂缓，等待口径确认"}],
                "evidence_ids": ["B-04"],
                "reason": "负责人明确先暂缓。",
                "related_decision_id": "K1",
            }
        ]
    )
    client, _ = app_factory([resp_a, resp_b], max_model_calls=1)
    ws = make(client, chat_a, table)
    data = run_analyze(client, ws)
    rev = data["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K1", action="defer", reason="等客户回复")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    r = post(client, "/api/continue", ws["workspace_id"], r.json()["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = upload(client, chat=chat_b, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    r = analyze(client, r.json())
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    k2 = next(d for d in out["preview"]["decisions"] if d["id"] == "K2")
    assert k2["related_decision_id"] == "K1"
    r = post(
        client,
        "/api/decisions/K2/unlink-reminder",
        ws["workspace_id"],
        rev,
        reason="新消息只是另一个客户的口径，不是同一件事",
    )
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    k2 = next(d for d in out["preview"]["decisions"] if d["id"] == "K2")
    assert "related_decision_id" not in k2
    assert k2["unlinked_reminder_id"] == "K1"
    assert k2["unlinked_reason"] == "新消息只是另一个客户的口径，不是同一件事"
    deferred = out["preview"]["history"]["deferred"]
    assert [d["id"] for d in deferred] == ["K1"]
    assert not deferred[0].get("resolved_by")
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K2", action="confirm")
    assert r.status_code == 200, r.text
    out = r.json()
    deferred = out["preview"]["history"]["deferred"]
    assert [d["id"] for d in deferred] == ["K1"]
    assert not deferred[0].get("resolved_by")


def test_merge_defer_undo_batch_quotes_and_history(app_factory):
    chat_a = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,项目负责人,W-01 等客户把样本发来后再核对，先暂缓更新。\n"
    )
    resp_a = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "暂缓更新 W-01 当前安排",
                "changes": [{"field": "当前安排", "proposed": "待客户样本核对后更新"}],
                "evidence_ids": ["M-1"],
                "reason": "负责人要求等样本。",
            }
        ]
    )
    chat_b = (
        "编号,时间,来源,内容\n"
        "E-1,9 月 17 日 10:00,客服,W-01 已用客户样本核对跨页总额，可在当前安排里写核对完成，等负责人验收后再更新。\n"
    )
    resp_b = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "依据客服核查更新进展",
                "changes": [{"field": "当前安排", "proposed": "已用客户样本核对跨页总额，待负责人验收"}],
                "evidence_ids": ["E-1"],
                "reason": "客服完成核对。",
                "related_decision_id": "K1",
            }
        ]
    )
    client, _ = app_factory([resp_a, resp_b], max_model_calls=1)
    ws = make(client, chat_a)
    data = run_analyze(client, ws)
    rev = data["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K1", action="defer", reason="等客服核查结果")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    first_export = r.json()
    assert "批次：" in first_export["files"]["change_note"]["content"]
    r = post(client, "/api/continue", ws["workspace_id"], r.json()["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = upload(client, chat=chat_b, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    r = analyze(client, r.json())
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K2", action="defer", reason="等负责人验收后再更新")
    assert r.status_code == 200, r.text
    merged = r.json()
    assert merged["merged_into"] == "K1"
    assert merged["merge_id"] == "MR1"
    rev = merged["revision"]
    preview = merged["preview"]
    assert preview["merges"] == [
        {"reminder_id": "K1", "merged_from": "K2", "batch_id": preview["batch_id"]}
    ]
    old = preview["history"]["deferred"][0]
    assert old["evidence_ids"] == ["M-1", "E-1"]
    assert old["reason"] == "等负责人验收后再更新"
    assert "等客服核查结果" in old["reason_history"]

    # 撤销本次合并：恢复旧提醒 + 原待处理决定
    r = post(client, "/api/reminders/K1/undo-merge", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    undone = r.json()
    rev = undone["revision"]
    preview = undone["preview"]
    assert preview["merges"] == []
    old = preview["history"]["deferred"][0]
    assert old["id"] == "K1"
    assert old["evidence_ids"] == ["M-1"]
    assert old["reason"] == "等客服核查结果"
    assert "reason_history" not in old or not old["reason_history"]
    k2 = next(d for d in preview["decisions"] if d["id"] == "K2")
    assert k2["state"] == "pending"
    assert "related_decision_id" in k2
    # 再次合并，验证原话各展示一次且标注批次
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K2", action="defer", reason="等负责人验收后再更新")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    md = exp["files"]["change_note"]["content"]
    assert "原暂缓原因：等客服核查结果" in md
    assert "本次暂缓原因：等负责人验收后再更新" in md
    assert md.count("> M-1 ·") == 1
    assert md.count("> E-1 ·") == 1
    batch1 = first_export["batch_id"]
    batch2 = preview["batch_id"]
    assert f"批次：{batch1}" in md and f"批次：{batch2}" in md
    import csv
    import io

    rows = list(csv.reader(io.StringIO(exp["files"]["task_table"]["content"].lstrip("\ufeff"))))
    sheet = next(o["sheet"] for o in (json.loads(row[6]) for row in rows[1:]) if "sheet" in o)
    assert sheet["quotes"]["M-1"]["batch"] == batch1
    assert sheet["quotes"]["E-1"]["batch"] == batch2
    r = post(client, "/api/continue", ws["workspace_id"], exp["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/reminders/K1/undo-merge", ws["workspace_id"], rev)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "MERGE_NOT_FOUND"


def test_per_record_corrections_defer_adopt_and_no_silent_skip(app_factory):
    chat1 = (
        "编号,时间,来源,内容\n"
        "S1,9 月 16 日 09:00,项目负责人,W-01 改由周宁接手，交付日调整到 9 月 19 日。\n"
    )
    resp1 = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "W-01 交接改期",
                "changes": [
                    {"field": "责任人", "proposed": "周宁"},
                    {"field": "截止日", "proposed": "9 月 19 日"},
                ],
                "evidence_ids": ["S1"],
                "reason": "负责人明确交接。",
            }
        ]
    )
    chat2 = (
        "编号,时间,来源,内容\n"
        "S1,9 月 17 日 09:00,项目负责人,W-01 改由林川负责，交付日调整到 9 月 20 日。\n"
        "S2,9 月 17 日 09:10,项目负责人,W-02 请销售纠正之前已经跟客户说的上线时间，本期先不做。\n"
    )
    resp2 = model_response(
        actions=[
            {
                "task_id": "W-02",
                "summary": "销售纠正之前对客户的上线时间预期",
                "owner": "销售",
                "due": "未定",
                "evidence_ids": ["S2"],
            }
        ]
    )
    client, fake = app_factory([resp1, resp2], max_model_calls=1)
    ws = make(client, chat1)
    data = run_analyze(client, ws)
    rev = data["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K1", action="confirm")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    r = post(client, "/api/continue", ws["workspace_id"], r.json()["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = upload(client, chat=chat2, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    preview = r.json()
    assert len(preview["changed_records"]) == 1
    changed = preview["changed_records"][0]
    assert changed["id"] == "S1"
    assert changed["new_record"]["内容"].startswith("W-01 改由林川")
    assert changed["old_decision_summaries"]
    assert changed["old_decision_summaries"][0]["summary"] == "W-01 交接改期"
    assert preview["new_record_count"] == 1  # 只有 S2 是全新记录
    calls_before = len(fake.calls)
    r = analyze(client, preview)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RECORD_CHANGED_NEEDS_REVIEW"
    assert len(fake.calls) == calls_before

    r = analyze(
        client,
        preview,
        correction_decisions=[{"record_id": "S1", "action": "defer"}],
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "CORRECTION_REASON_REQUIRED"
    r = analyze(
        client,
        preview,
        correction_decisions=[{"record_id": "S9", "action": "adopt"}],
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_CORRECTIONS"
    r = analyze(
        client,
        preview,
        correction_decisions=[
            {"record_id": "S1", "action": "adopt"},
            {"record_id": "S1", "action": "defer", "reason": "重复"},
        ],
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_CORRECTIONS"

    r = analyze(
        client,
        preview,
        correction_decisions=[
            {"record_id": "S1", "action": "defer", "reason": "先不采用旧编号的新内容，等核对"}
        ],
    )
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    sent = json.loads(fake.calls[-1][1]["content"])
    assert [r["编号"] for r in sent["new_records"]] == ["S2"]
    deferred = out["preview"]["deferred_corrections"]
    assert len(deferred) == 1
    assert deferred[0]["record_id"] == "S1"
    assert deferred[0]["state"] == "deferred"
    assert deferred[0]["reason"] == "先不采用旧编号的新内容，等核对"
    assert deferred[0]["evidence_key"].startswith("S1@")
    assert out["preview"]["changed_records"] == []
    assert out["actions_added"] == ["F1"]

    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    md = exp["files"]["change_note"]["content"]
    assert "## 暂缓的更正" in md
    assert "记录 S1" in md
    assert "先不采用旧编号的新内容，等核对" in md
    assert "W-01 改由林川负责" in md
    rows = list(__import__("csv").reader(__import__("io").StringIO(exp["files"]["task_table"]["content"].lstrip("\ufeff"))))
    sheet = next(o["sheet"] for o in (json.loads(row[6]) for row in rows[1:]) if "sheet" in o)
    assert sheet["corrections"][0]["record_id"] == "S1"
    assert sheet["corrections"][0]["reason"].startswith("先不采用")
    seen = sheet["seen"]["S1"]
    assert isinstance(seen, list) and len(seen) == 2
    r = post(client, "/api/continue", ws["workspace_id"], exp["revision"])
    assert r.status_code == 200, r.text
    r = upload(client, task_table=exp["files"]["task_table"]["content"])
    assert r.status_code == 200, r.text
    reloaded = r.json()
    assert reloaded["history"]["deferred_corrections"][0]["record_id"] == "S1"
    assert reloaded["history"]["deferred_corrections"][0]["reason"].startswith("先不采用")


def test_correction_adopt_and_all_deferred_no_model_call(app_factory):
    chat1 = "编号,时间,来源,内容\nS1,9 月 16 日 09:00,项目负责人,W-01 改由周宁接手，交付日调整到 9 月 19 日。\n"
    resp1 = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "交接改期",
                "changes": [
                    {"field": "责任人", "proposed": "周宁"},
                    {"field": "截止日", "proposed": "9 月 19 日"},
                ],
                "evidence_ids": ["S1"],
                "reason": "负责人明确交接。",
            }
        ]
    )
    chat2 = "编号,时间,来源,内容\nS1,9 月 17 日 09:00,项目负责人,W-01 改由林川负责，交付日调整到 9 月 20 日。\n"
    resp2 = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "按更正后的负责人调整",
                "changes": [
                    {"field": "责任人", "proposed": "林川"},
                    {"field": "截止日", "proposed": "9 月 20 日"},
                ],
                "evidence_ids": ["S1@latest"],
                "reason": "按最新原话。",
            }
        ]
    )
    client, fake = app_factory([resp1, resp2], max_model_calls=1)
    ws = make(client, chat1)
    data = run_analyze(client, ws)
    rev = data["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K1", action="confirm")
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    r = post(client, "/api/continue", ws["workspace_id"], r.json()["revision"])
    rev = r.json()["revision"]
    r = upload(client, chat=chat2, workspace_id=ws["workspace_id"])
    preview = r.json()
    key = preview["changed_records"][0]["evidence_key"]
    # 响应中写占位 evidence_key，验证时替换为真实 evidence_key
    resp2["decisions"][0]["evidence_ids"] = [key]
    r = analyze(
        client,
        preview,
        correction_decisions=[{"record_id": "S1", "action": "adopt"}],
    )
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    sent = json.loads(fake.calls[-1][1]["content"])
    assert sent["new_records"][0]["evidence_key"] == key
    assert sent["new_records"][0]["corrects_previous_version"] is True
    k2 = next(d for d in out["preview"]["decisions"] if d["id"] == "K2")
    assert k2["state"] == "pending"
    # 旧决定仍在历史里，不被覆盖
    old = next(d for d in out["preview"]["decisions"] if d["id"] == "K1")
    assert old["origin"] == "history" and old["state"] == "confirmed"
    assert old["changes"][0]["after"] == "周宁"
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K2", action="confirm")
    assert r.status_code == 200, r.text
    task = next(t for t in r.json()["preview"]["tasks"] if t["编号"] == "W-01")
    assert task["责任人"] == "林川" and task["截止日"] == "9 月 20 日"
    r = post(client, "/api/export", ws["workspace_id"], r.json()["revision"])
    assert r.status_code == 200, r.text
    md = r.json()["files"]["change_note"]["content"]
    assert "按更正后的负责人调整" in md

    # 全部暂缓更正：不调用模型，仍可导出并留下暂缓记录
    chat3 = "编号,时间,来源,内容\nS1,9 月 18 日 09:00,项目负责人,W-01 改由周宁负责，交付日调整到 9 月 18 日。\n"
    c3, fake3 = app_factory([resp1, resp2], max_model_calls=1)
    ws3 = make(c3, chat1)
    d3 = run_analyze(c3, ws3)
    rev3 = d3["revision"]
    r = post(c3, "/api/decisions", ws3["workspace_id"], rev3, decision_id="K1", action="confirm")
    rev3 = r.json()["revision"]
    r = post(c3, "/api/export", ws3["workspace_id"], rev3)
    r = post(c3, "/api/continue", ws3["workspace_id"], r.json()["revision"])
    rev3 = r.json()["revision"]
    r = upload(c3, chat=chat3, workspace_id=ws3["workspace_id"])
    preview3 = r.json()
    rev3 = preview3["revision"]
    calls_before = len(fake3.calls)
    r = analyze(
        c3,
        preview3,
        correction_decisions=[{"record_id": "S1", "action": "defer", "reason": "暂不采用这次更正"}],
    )
    assert r.status_code == 200, r.text
    out3 = r.json()
    assert out3["skipped"] is True
    assert out3["skip_reason"] == "corrections_deferred"
    assert len(fake3.calls) == calls_before
    assert out3["preview"]["metrics"]["current_batch"]["model_calls"] == 0  # 本批全部暂缓，不调用模型
    assert out3["preview"]["metrics"]["totals"]["model_calls"] == 1  # 历史仍只有第一批的调用
    assert out3["preview"]["analysis"]["calls"] == 0
    assert out3["preview"]["deferred_corrections"][0]["record_id"] == "S1"
    r = post(c3, "/api/export", ws3["workspace_id"], out3["revision"])
    assert r.status_code == 200, r.text
    assert "## 暂缓的更正" in r.json()["files"]["change_note"]["content"]


def test_neutral_questions_guard_and_ai_summary_followup_focus(app_factory):
    chat = (
        "编号,时间,来源,内容\n"
        "A-08,9 月 16 日 09:00,客服,客户反馈页面使用不顺，但没说具体页面和情况，暂时联系不上客户。\n"
    )
    neutral = model_response(
        items=[
            {
                "kind": "to_verify",
                "summary": "客户反馈页面使用不顺，具体页面和表现待确认",
                "questions": [
                    "具体是哪个页面或位置？",
                    "当时做了什么操作？",
                    "预期结果和实际表现分别是什么？",
                ],
                "evidence_ids": ["A-08"],
                "reason": "缺少可归属的客观信息。",
            }
        ]
    )
    client, _ = app_factory([neutral], max_model_calls=1)
    ws = make(client, chat)
    data = run_analyze(client, ws)
    summary = data["preview"]["ai_summary"]
    assert summary["no_change_work"] is True
    assert summary["pending_decisions"] == 0
    assert summary["decision_count"] == 0
    assert summary["headline"].startswith("本批无需改表")
    assert summary["open_items"] == 1
    assert summary["open_followups"] == 1
    assert summary["followup_people"] == []
    assert summary["checked_message_count"] == 1
    assert "W-01" in summary["unmentioned_task_ids"]
    assert summary["involved_fields"] == []

    biased = model_response(
        items=[
            {
                "kind": "to_verify",
                "summary": "疑似 W-01 账单导出页面问题",
                "questions": ["是不是与 W-01 有关？"],
                "evidence_ids": ["A-08"],
            }
        ]
    )
    c2, _ = app_factory([biased], max_model_calls=1)
    w2 = make(c2, chat)
    r = analyze(c2, w2)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "中立" in r.json()["error"]["message"]


def test_metrics_failures_cost_retries_effort_and_batch_snapshots(app_factory):
    response = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "记录开发进展",
                "changes": [{"field": "当前安排", "proposed": "开发完成，待发送测试版"}],
                "evidence_ids": ["M-1"],
                "reason": "开发说自测通过。",
            }
        ]
    )
    chat = "编号,时间,来源,内容\nM-1,9 月 16 日 09:00,开发,W-01 开发完成，自测通过，准备发测试版。\n"
    client, fake = app_factory(
        [AppError("MODEL_TIMEOUT", "模型调用超时；已保留上传内容和已确认决定。", 504), response],
        max_model_calls=1,
    )
    ws = make(client, chat)
    wsid = ws["workspace_id"]
    r = analyze(client, ws)
    assert r.status_code == 504
    failed = r.json()["error"]
    assert failed["code"] == "MODEL_TIMEOUT"
    after_fail = client.get(f"/api/workspaces/{wsid}").json()
    assert after_fail["revision"] == ws["revision"]  # 失败不改业务修订号
    assert after_fail["metrics"]["analysis_runs"][0]["status"] == "failed"
    assert after_fail["metrics"]["analysis_runs"][0]["error_code"] == "MODEL_TIMEOUT"
    assert after_fail["metrics"]["analysis_runs"][0]["cost"] is None
    assert after_fail["metrics"]["current_batch"]["failures"] == 1

    fake.cost = 0.012
    r = analyze(client, after_fail)
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    metrics = out["preview"]["metrics"]
    assert metrics["current_batch"]["model_calls"] == 2
    assert metrics["current_batch"]["failures"] == 1
    assert metrics["current_batch"]["retries"] == 0
    assert metrics["current_batch"]["pending"] == 1
    assert metrics["current_batch"]["cost"] is None  # 有未知费用时留空，不编造
    assert metrics["current_batch"]["input_tokens"] == 100
    assert metrics["current_batch"]["output_tokens"] == 50
    assert out["preview"]["analysis"]["cost"] == 0.012

    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="confirm")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    assert out["preview"]["metrics"]["current_batch"]["direct_adopted"] == 1
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    r = post(client, "/api/continue", wsid, r.json()["revision"])
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    hist_batches = out["metrics"]["history_batches"]
    assert len(hist_batches) == 1
    assert hist_batches[0]["direct_adopted"] == 1
    assert hist_batches[0]["model_calls"] == 2
    assert hist_batches[0]["failures"] == 1
    assert hist_batches[0]["cost"] is None
    totals = out["metrics"]["totals"]
    assert totals["model_calls"] == 2
    assert totals["failures"] == 1
    assert totals["direct_adopted"] == 1
    assert totals["cost"] is None

    # 人时对比：质量未达标不计算净节时；达标后才计算
    manual = {k: 10 for k in ("整理", "核对", "交接", "追问", "回填", "返工")}
    tool = {k: 2 for k in ("整理", "核对", "交接", "追问", "回填", "返工")}
    r = post(
        client,
        "/api/metrics/effort",
        wsid,
        rev,
        quality_passed=False,
        manual_minutes={k: v for k, v in manual.items() if k != "返工"},
        tool_minutes=tool,
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_EFFORT"
    r = post(
        client,
        "/api/metrics/effort",
        wsid,
        rev,
        quality_passed=False,
        manual_minutes=manual,
        tool_minutes=tool,
        quality_note="先记录，质量待复核",
    )
    assert r.status_code == 200, r.text
    rec = r.json()["effort"]
    assert rec["manual_total"] == 60.0 and rec["tool_total"] == 12.0
    assert rec["net_saved"] is None
    assert r.json()["revision"] == rev  # 增效记录不改变业务修订号
    assert len(r.json()["preview"]["metrics"]["effort"]) == 1
    r = post(
        client,
        "/api/metrics/effort",
        wsid,
        rev,
        quality_passed=True,
        manual_minutes=manual,
        tool_minutes=tool,
        quality_note="两项均达到验收标准",
    )
    assert r.status_code == 200, r.text
    rec = r.json()["effort"]
    assert rec["net_saved"] == 48.0
    assert rec["quality_passed"] is True
    assert len(r.json()["preview"]["metrics"]["effort"]) == 2

    # 明确费用可用时才汇总费用
    c2, fake2 = app_factory([response], max_model_calls=1)
    fake2.cost = 0.02
    w2 = make(c2, chat)
    d2 = run_analyze(c2, w2)
    assert d2["preview"]["metrics"]["current_batch"]["cost"] == 0.02
    rev2 = d2["revision"]
    r = post(c2, "/api/decisions", w2["workspace_id"], rev2, decision_id="K1", action="confirm")
    rev2 = r.json()["revision"]
    r = post(c2, "/api/export", w2["workspace_id"], rev2)
    r = post(c2, "/api/continue", w2["workspace_id"], r.json()["revision"])
    out2 = r.json()
    assert out2["metrics"]["totals"]["cost"] == 0.02


def test_continuous_reimport_exported_table_and_batch_preserves_everything(app_factory):
    table = (
        "编号,工作项,责任人,当前安排,截止日,验收条件\n"
        "W-01,全部导出,林川,开发中,9 月 18 日,支持全部导出\n"
        "W-03,旧链接核查,周宁,等待核查,9 月 16 日,确认影响范围\n"
    )
    chat_a = (
        "编号,时间,来源,内容\n"
        "A-09,9 月 16 日 09:00,项目负责人,W-01 仍按 9 月 18 日交付，林川负责。客服需要提供一份跨页的核对样本。\n"
    )
    resp_a = model_response(
        unchanged=[
            {
                "task_id": "W-01",
                "reason": "负责人要求保留当前负责人和交付日。",
                "evidence_ids": ["A-09"],
            }
        ],
        actions=[
            {
                "task_id": "W-01",
                "summary": "客服提供跨页核对样本",
                "owner": "客服",
                "due": "未定",
                "evidence_ids": ["A-09"],
            }
        ],
    )
    chat_b = (
        "编号,时间,来源,内容\n"
        "B-05,9 月 17 日 09:00,开发,W-01 全部导出已经做完，自测通过，准备发测试版。\n"
    )
    resp_b = model_response(
        decisions=[
            {
                "task_id": "W-01",
                "summary": "记录开发进展",
                "changes": [{"field": "当前安排", "proposed": "全部导出开发完成，自测通过，待发送测试版"}],
                "evidence_ids": ["B-05"],
                "reason": "开发完成并自测通过。",
            }
        ]
    )
    client, fake = app_factory([resp_a, resp_b], max_model_calls=1)
    ws = make(client, chat_a, table)
    data = run_analyze(client, ws)
    rev = data["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    r = post(client, "/api/continue", ws["workspace_id"], r.json()["revision"])
    rev = r.json()["revision"]
    r = upload(client, chat=chat_b, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    r = analyze(client, r.json())
    assert r.status_code == 200, r.text
    out_b = r.json()
    rev = out_b["revision"]
    r = post(client, "/api/decisions", ws["workspace_id"], rev, decision_id="K1", action="modify", changes={"当前安排": "全部导出开发完成，自测通过，测试版待发送（人工核对）"}, reason="明确测试版还没发", summary="人工确认开发进展")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", ws["workspace_id"], rev)
    assert r.status_code == 200, r.text
    exported_b = r.json()
    exported_csv = exported_b["files"]["task_table"]["content"]
    r = post(client, "/api/export", ws["workspace_id"], exported_b["revision"])
    assert r.status_code == 200
    assert r.json()["files"]["change_note"]["content"] == exported_b["files"]["change_note"]["content"]

    # 单文件交接：新工作区只上传七列 CSV 仍能读到动作、原话和人工改写
    r = upload(client, task_table=exported_csv)
    assert r.status_code == 200, r.text
    handoff = r.json()
    task = next(t for t in handoff["tasks"] if t["编号"] == "W-01")
    assert task["当前安排"] == "全部导出开发完成，自测通过，测试版待发送（人工核对）"
    assert handoff["history"]["actions"][0]["summary"] == "客服提供跨页核对样本"
    assert handoff["history"]["actions"][0]["state"] == "open"
    assert handoff["history"]["quotes"]["A-09"]["content"].startswith("W-01 仍按")
    k2_hist = next(d for d in handoff["decisions"] if d["id"] == "K1")
    assert k2_hist["final_summary"] == "人工确认开发进展"
    assert k2_hist["summary"] == "记录开发进展"

    # 原工作区继续下一批并原样重导同一份 B 聊天：第三次模型调用 0 次，重复不重新处置
    r = post(client, "/api/continue", ws["workspace_id"], exported_b["revision"])
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    calls_before = len(fake.calls)
    r = upload(client, chat=chat_b, workspace_id=ws["workspace_id"])
    assert r.status_code == 200, r.text
    preview_c = r.json()
    assert preview_c["seen_duplicate_count"] == 1
    assert preview_c["new_record_count"] == 0
    r = analyze(client, preview_c)
    assert r.status_code == 200, r.text
    out_c = r.json()
    assert out_c["skipped"] is True
    assert out_c["skip_reason"] == "no_new_records"
    assert len(fake.calls) == calls_before
    assert out_c["preview"]["counts"]["pending"] == 0
    out_c = out_c["preview"]
    task_c = next(t for t in out_c["tasks"] if t["编号"] == "W-01")
    assert task_c["当前安排"] == "全部导出开发完成，自测通过，测试版待发送（人工核对）"
    actions = out_c["actions"]
    assert actions and actions[0]["summary"] == "客服提供跨页核对样本"
    assert out_c["history"]["quotes"]["A-09"]["content"].startswith("W-01 仍按")
    r = post(client, "/api/export", ws["workspace_id"], out_c["revision"])
    assert r.status_code == 200, r.text
    csv_c = r.json()["files"]["task_table"]["content"]
    # 业务字段一致（忽略文件名/修订号等外围元数据以及记录版本变化）
    def business_rows(text):
        import csv
        import io

        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        return [[row[i] for i in (0, 1, 2, 3, 4, 5)] for row in rows]

    assert business_rows(csv_c) == business_rows(exported_csv)


# ---------------------------------------------------------------------------
# GPT 联调复测补充：验收条件只能由同一任务负责人明确批准；同号新旧证据版本隔离
# ---------------------------------------------------------------------------
import copy  # noqa: E402

from app.schemas.api import DecisionRequest  # noqa: E402
from app.services import decisions  # noqa: E402
from app.services.workspace import effective_tasks  # noqa: E402


def _synthetic_workspace(tasks, chat_records, history_quotes=None, evidence_keys=None, decisions_list=None):
    return {
        "schema_version": 1,
        "workspace_id": "ws_abcdef12",
        "batch_seq": 2,
        "batch_id": "ws_abcdef12-b2",
        "revision": 5,
        "task_table": {
            "filename": "t.csv",
            "columns": ["编号", "工作项", "责任人", "当前安排", "截止日", "验收条件"],
            "tasks": copy.deepcopy(tasks),
            "has_history": True,
        },
        "chat": {
            "filename": "c.csv",
            "records": copy.deepcopy(chat_records),
            "duplicate_count": 0,
            "raw_record_count": len(chat_records),
        },
        "history": {
            "decisions": [],
            "items": [],
            "risks": [],
            "unchanged": [],
            "actions": [],
            "deferred_corrections": [],
            "quotes": copy.deepcopy(history_quotes or {}),
            "seen": {"E-01": "oldfingerprint"},
        },
        "current": {
            "decisions": copy.deepcopy(decisions_list or []),
            "items": [],
            "risks": [],
            "unchanged": [],
            "actions": [],
            "action_suggestions": [],
            "deferred_corrections": [],
            "merges": [],
            "analyzed_ids": [],
            "analysis": None,
            "analysis_attempted": True,
            "exported": None,
            "corrections": [],
            "evidence_keys": copy.deepcopy(evidence_keys or {}),
        },
        "metrics": {"analysis_runs": [], "batches": [], "effort": []},
        "warnings": [],
    }


def test_acceptance_criteria_approval_classifier_and_fixed_b_regression(app_factory):
    task_w02 = {"编号": "W-02", "工作项": "邀请新成员前增加审批"}
    assert permissions.is_acceptance_criteria_approval(
        {
            "来源": "项目负责人",
            "内容": "W-02 我同意按客户乙补充的审批规则作为验收条件：仅首次邀请外部成员时审批，由企业管理员批准。",
        },
        task_w02,
    )
    assert permissions.is_acceptance_criteria_approval(
        {"来源": "项目负责人", "内容": "W-02 验收条件改为仅首次邀请外部成员时审批，内部成员邀请不用。"},
        task_w02,
    )
    negative = [
        {
            "来源": "销售",
            "内容": "客户乙补充了邀请审批材料：仅首次邀请外部成员时审批，由企业管理员批准；内部成员邀请不用。",
        },
        {"来源": "项目负责人", "内容": "客户乙材料收到了。W-02 本期依然不做，请销售纠正之前的时间承诺。"},
        {"来源": "项目负责人", "内容": "W-01 我同意按客户材料作为 W-01 验收条件。"},
        {"来源": "项目负责人", "内容": "W-02 验收条件保持未定。"},
        {"来源": "项目负责人", "内容": "W-02 是否批准验收条件改为客户细则？"},
        {"来源": "项目负责人", "内容": "尚未批准 W-02 验收条件。"},
        {"来源": "项目负责人", "内容": "W-02 等验收后再确认验收条件。"},
    ]
    for record in negative:
        assert not permissions.is_acceptance_criteria_approval(record, task_w02), record

    chat = (
        "编号,时间,来源,内容\n"
        "B-02,9 月 16 日 09:20,销售,\"客户乙补充了邀请审批材料，我已附上。目前还是希望 18 日上线，我昨晚已经跟他们说应该能赶上。材料：仅首次邀请外部成员时审批，由企业管理员批准；内部成员邀请不用。\"\n"
        "B-03,9 月 16 日 10:00,项目负责人,客户乙材料收到了。W-02 本期依然不做，请销售纠正之前的时间承诺。后续排期另议。\n"
    )
    # 固定的历史真实模型输出 K3：只有销售转述材料，却提议把客户细则写进验收条件
    fixed_k3 = model_response(
        decisions=[
            {
                "task_id": "W-02",
                "summary": "依据客户乙补充材料细化 W-02 验收条件，排期不变",
                "changes": [
                    {
                        "field": "验收条件",
                        "proposed": "仅首次邀请外部成员时审批，由企业管理员批准；内部成员邀请不用",
                        "evidence_ids": ["B-02"],
                    }
                ],
                "evidence_ids": ["B-02", "B-03"],
                "reason": "销售原话附上客户乙补充材料。",
                "uncertain_points": ["材料为销售转述，是否为正式需求口径待项目负责人确认"],
            }
        ]
    )
    client, fake = app_factory([fixed_k3], max_model_calls=1)
    ws = make(client, chat)
    r = analyze(client, ws)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "验收条件" in r.json()["error"]["message"]
    assert "项目负责人" in r.json()["error"]["message"]
    after = client.get(f"/api/workspaces/{ws['workspace_id']}").json()
    assert [d for d in after["decisions"] if d["origin"] == "current"] == []
    assert next(t for t in after["tasks"] if t["编号"] == "W-02")["验收条件"] == "未定"

    # 负责人明确批准同一任务验收条件时允许写入
    chat_ok = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:20,项目负责人,W-02 我同意按客户乙补充的审批规则作为验收条件：仅首次邀请外部成员时审批，由企业管理员批准。\n"
    )
    approved = model_response(
        decisions=[
            {
                "task_id": "W-02",
                "summary": "负责人批准 W-02 验收条件",
                "changes": [
                    {
                        "field": "验收条件",
                        "proposed": "仅首次邀请外部成员时审批，由企业管理员批准",
                        "evidence_ids": ["M-1"],
                    }
                ],
                "evidence_ids": ["M-1"],
                "reason": "项目负责人明确同意。",
            }
        ]
    )
    c2, _ = app_factory([approved], max_model_calls=1)
    w2 = make(c2, chat_ok)
    r = analyze(c2, w2)
    assert r.status_code == 200, r.text
    out = r.json()
    r = post(
        c2,
        "/api/decisions",
        w2["workspace_id"],
        out["revision"],
        decision_id="K1",
        action="confirm",
    )
    assert r.status_code == 200, r.text
    assert (
        next(t for t in r.json()["preview"]["tasks"] if t["编号"] == "W-02")["验收条件"]
        == "仅首次邀请外部成员时审批，由企业管理员批准"
    )


def test_confirm_modify_guards_and_same_id_evidence_versions():
    tasks = [
        {
            "编号": "W-01",
            "工作项": "账单导出",
            "责任人": "林川",
            "当前安排": "开发中",
            "截止日": "9 月 18 日",
            "验收条件": "跨页无遗漏",
        },
        {
            "编号": "W-02",
            "工作项": "邀请新成员前增加审批",
            "责任人": "周宁",
            "当前安排": "本期不做，保留待讨论",
            "截止日": "未定",
            "验收条件": "未定",
        },
    ]
    pending_template = {
        "id": "K1",
        "task_id": "W-01",
        "state": "pending",
        "summary": "记录验收",
        "evidence_ids": [],
        "changes": [],
        "reason": "测试",
        "ai_reason": "测试",
        "origin": "current",
    }

    def decision_for(field, before, proposed, evidence_ids, **extra):
        d = copy.deepcopy(pending_template)
        d.update(extra)
        d["evidence_ids"] = list(evidence_ids)
        d["changes"] = [
            {
                "field": field,
                "before": before,
                "proposed": proposed,
                "after": before,
                "evidence_ids": list(evidence_ids),
            }
        ]
        return d

    # 同号更正：旧版 E-01 来自客服不能放行；新版 E-01@... 来自负责人可以写入
    old_quote = {"time": "9 月 16 日", "source": "客服核查", "content": "W-01 自测完成，结果已提交。"}
    new_chat = [{"编号": "E-01", "时间": "9 月 17 日", "来源": "项目负责人", "内容": "W-01 已验收"}]

    def check_versions(evidence_id, expect_ok):
        for action in ("confirm", "modify"):
            d = decision_for(
                "当前安排",
                "开发中",
                "已验收" if action == "confirm" else "核查完成",
                [evidence_id],
                acceptance_claim=True,
                requires_acceptance_confirmation=True,
            )
            w = _synthetic_workspace(
                tasks,
                new_chat,
                history_quotes={"E-01": old_quote},
                evidence_keys={"E-01": "E-01@0a1b2c3d4e5f"},
                decisions_list=[d],
            )
            req = (
                DecisionRequest(
                    workspace_id=w["workspace_id"],
                    revision=5,
                    decision_id="K1",
                    action="confirm",
                    confirm_acceptance=True,
                )
                if action == "confirm"
                else DecisionRequest(
                    workspace_id=w["workspace_id"],
                    revision=5,
                    decision_id="K1",
                    action="modify",
                    changes={"当前安排": "已验收"},
                    reason="人工改验收",
                    confirm_acceptance=True,
                )
            )
            if expect_ok:
                dec, _ = decisions.apply_decision(w, req)
                assert dec["state"] in ("confirmed", "modified")
                assert effective_tasks(w)[0]["当前安排"] == "已验收"
            else:
                try:
                    decisions.apply_decision(w, req)
                except AppError as exc:
                    assert exc.code == "ACCEPTANCE_EVIDENCE_MISSING", (evidence_id, action, exc.code)
                else:
                    raise AssertionError(f"{evidence_id} {action} 不应通过旧版/无依据验收")
                assert w["current"]["decisions"][0]["state"] == "pending"

    check_versions("E-01", False)
    check_versions("E-01@0a1b2c3d4e5f", True)

    # 无更正的正常路径
    w_norm = _synthetic_workspace(
        tasks,
        new_chat,
        history_quotes={},
        evidence_keys={"E-01": "E-01"},
        decisions_list=[
            decision_for("当前安排", "开发中", "已验收", ["E-01"], acceptance_claim=True, requires_acceptance_confirmation=True)
        ],
    )
    dec, _ = decisions.apply_decision(
        w_norm,
        DecisionRequest(
            workspace_id=w_norm["workspace_id"],
            revision=5,
            decision_id="K1",
            action="confirm",
            confirm_acceptance=True,
        ),
    )
    assert dec["state"] == "confirmed"

    # 客户材料/收到材料不能改写验收条件：confirm 与 modify 都被拦截，即使带 confirm_acceptance=true
    customer_chat = [
        {
            "编号": "B-02",
            "时间": "9 月 16 日 09:20",
            "来源": "销售",
            "内容": "客户乙补充了邀请审批材料，我已附上。材料：仅首次邀请外部成员时审批，由企业管理员批准；内部成员邀请不用。",
        },
        {
            "编号": "B-03",
            "时间": "9 月 16 日 10:00",
            "来源": "项目负责人",
            "内容": "客户乙材料收到了。W-02 本期依然不做，请销售纠正之前的时间承诺。",
        },
    ]
    customer = "仅首次邀请外部成员时审批，由企业管理员批准；内部成员邀请不用"
    for action in ("confirm", "modify"):
        d = decision_for(
            "验收条件",
            "未定",
            "客户补充口径待确认" if action == "modify" else customer,
            ["B-02", "B-03"],
        )
        d["task_id"] = "W-02"
        w = _synthetic_workspace(tasks, customer_chat, decisions_list=[d])
        req = (
            DecisionRequest(
                workspace_id=w["workspace_id"],
                revision=5,
                decision_id="K1",
                action="confirm",
                confirm_acceptance=True,
            )
            if action == "confirm"
            else DecisionRequest(
                workspace_id=w["workspace_id"],
                revision=5,
                decision_id="K1",
                action="modify",
                changes={"验收条件": customer},
                reason="人工写入客户材料",
                confirm_acceptance=True,
            )
        )
        try:
            decisions.apply_decision(w, req)
        except AppError as exc:
            assert exc.code == "ACCEPTANCE_CRITERIA_APPROVAL_MISSING", (action, exc.code)
        else:
            raise AssertionError(f"{action} 不应把未获负责人批准的客户材料写入验收条件")
        assert w["current"]["decisions"][0]["state"] == "pending"
        assert effective_tasks(w)[1]["验收条件"] == "未定"

    # 同一任务负责人明确批准时，confirm 与 modify 可通过
    approved_chat = [
        {
            "编号": "M-1",
            "时间": "9 月 17 日",
            "来源": "项目负责人",
            "内容": "W-02 我同意按客户乙补充的审批规则作为验收条件：仅首次邀请外部成员时审批，由企业管理员批准。",
        }
    ]
    for action in ("confirm", "modify"):
        d = decision_for(
            "验收条件",
            "未定",
            customer,
            ["M-1"],
        )
        d["task_id"] = "W-02"
        w = _synthetic_workspace(tasks, approved_chat, decisions_list=[d])
        req = (
            DecisionRequest(
                workspace_id=w["workspace_id"],
                revision=5,
                decision_id="K1",
                action="confirm",
                confirm_acceptance=True,
            )
            if action == "confirm"
            else DecisionRequest(
                workspace_id=w["workspace_id"],
                revision=5,
                decision_id="K1",
                action="modify",
                changes={"验收条件": customer},
                reason="按负责人批准内容调整",
                confirm_acceptance=True,
            )
        )
        dec, _ = decisions.apply_decision(w, req)
        assert dec["state"] in ("confirmed", "modified")
        assert effective_tasks(w)[1]["验收条件"] == customer
