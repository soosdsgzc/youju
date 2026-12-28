from __future__ import annotations

import csv
import io
import json

from app.services import history
from tests.conftest import CHAT_OK, TASK_TABLE, model_response, upload


def post(client, path, workspace_id, revision, **extra):
    payload = {"workspace_id": workspace_id, "revision": revision}
    payload.update(extra)
    return client.post(path, json=payload)


def parse_export_csv(content: str):
    assert content.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(content.lstrip("\ufeff"), newline="")))
    return rows[0], rows[1:]


def chat_csv(records: list[dict]) -> str:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(history.CHAT_FIELDS)
    for rec in records:
        writer.writerow([rec.get(f, "") for f in history.CHAT_FIELDS])
    return out.getvalue()


FIRST_DECISION = model_response(
    decisions=[
        {
            "task_id": "T-1",
            "summary": "阶段一进展",
            "changes": [{"field": "当前安排", "proposed": "阶段一完成"}],
            "evidence_ids": ["M-1"],
            "reason": "项目负责人说明了阶段一进展。",
        }
    ],
    unchanged=[{"task_id": "T-2", "reason": "销售希望不构成排期", "evidence_ids": ["M-2"]}],
)

NEW_CHAT = (
    "编号,时间,来源,内容\n"
    "E-1,9 月 17 日 10:00,客服核查,已用客户样本核对，结果已提交项目负责人，当前安排可写为核查完成，等待确认验收。\n"
)

MERGE_DECISION = {
    "task_id": "T-1",
    "summary": "依据客服核查更新进展",
    "changes": [{"field": "当前安排", "proposed": "核查完成，结果已提交，待负责人确认验收"}],
    "evidence_ids": ["E-1"],
    "reason": "客服核查完成，结果已提交，未写已验收。",
    "related_decision_id": "K1",
}


def setup_deferred(app_factory, tail_responses):
    client, fake = app_factory([FIRST_DECISION] + list(tail_responses), max_model_calls=1)
    ws = upload(client, task_table=TASK_TABLE, chat=CHAT_OK).json()
    wsid, rev = ws["workspace_id"], ws["revision"]
    r = post(client, "/api/analyze", wsid, rev)
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="defer", reason="等客服核查结果")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/continue", wsid, rev)
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = upload(client, chat=NEW_CHAT, workspace_id=wsid)
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    return client, fake, wsid, rev


def test_same_id_correction_requires_confirmation_and_versions_evidence(app_factory):
    new_record = {
        "编号": "M-1",
        "时间": "9 月 16 日 09:00",
        "来源": "项目负责人",
        "内容": "更正：T-1 改由乐安接手，截止日调整到 9 月 20 日。验收条件不变。",
    }
    fp = history.message_fingerprint(new_record)
    key = f"M-1@{fp[:12]}"
    second = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "按更正后的说法调整责任人",
                "changes": [{"field": "责任人", "proposed": "乐安"}],
                "evidence_ids": [key],
                "reason": "负责人更正了接手人。",
            }
        ]
    )
    client, fake = app_factory([FIRST_DECISION, second], max_model_calls=1)
    ws = upload(client, task_table=TASK_TABLE, chat=CHAT_OK).json()
    wsid, rev = ws["workspace_id"], ws["revision"]
    r = post(client, "/api/analyze", wsid, rev)
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="defer", reason="等客服核查结果")
    rev = r.json()["revision"]
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exported_csv = r.json()["files"]["task_table"]["content"]

    # 新工作区载入七列表，再上传同号更正记录（聊天文件内只有一个新版本，与旧 seen 冲突）
    ws2 = upload(client, task_table=exported_csv).json()
    wsid2, rev2 = ws2["workspace_id"], ws2["revision"]
    r = upload(client, chat=chat_csv([new_record]), workspace_id=wsid2)
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["changed_record_ids"] == ["M-1"]
    assert preview["changed_records"][0]["evidence_key"] == key
    assert preview["changed_records"][0]["new_record"]["内容"] == new_record["内容"]
    assert preview["changed_records"][0]["old_quote"]["content"].startswith("T-1 改由周宁接手")
    rev2 = preview["revision"]

    # 不确认 → 拒绝分析且不调用模型
    r = post(client, "/api/analyze", wsid2, rev2)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RECORD_CHANGED_NEEDS_REVIEW"
    assert "M-1" in r.json()["error"]["message"]
    assert len(fake.calls) == 1

    # 确认作为更正分析
    r = post(client, "/api/analyze", wsid2, rev2, confirm_corrections=["M-1"])
    assert r.status_code == 200, r.text
    data = r.json()
    rev2 = data["revision"]
    assert data["preview"]["evidence_keys"]["M-1"] == key
    dec = next(d for d in data["preview"]["decisions"] if d["origin"] == "current")
    assert dec["evidence_ids"] == [key]
    assert len(fake.calls) == 2
    sent = json.loads(fake.calls[1][1]["content"])
    assert sent["new_records"][0]["evidence_key"] == key
    assert sent["new_records"][0]["corrects_previous_version"] is True
    assert sent["new_records"][0]["previous_quote"]["content"].startswith("T-1 改由周宁接手")

    # 暂缓新决定后导出：seen 保留两版指纹；quotes 同时保留旧原话与新版原话（键不同）
    r = post(client, "/api/decisions", wsid2, rev2, decision_id=dec["id"], action="defer", reason="等负责人确认更正")
    assert r.status_code == 200, r.text
    rev2 = r.json()["revision"]
    r = post(client, "/api/export", wsid2, rev2)
    assert r.status_code == 200, r.text
    exp = r.json()
    _h, rows = parse_export_csv(exp["files"]["task_table"]["content"])
    objs = [json.loads(row[6]) for row in rows]
    sheet = next(o["sheet"] for o in objs if "sheet" in o)
    seen_m1 = sheet["seen"]["M-1"]
    assert isinstance(seen_m1, list) and len(seen_m1) == 2
    assert set(sheet["quotes"].keys()) == {"M-1", key}
    assert sheet["quotes"]["M-1"]["content"].startswith("T-1 改由周宁接手")
    assert sheet["quotes"][key]["content"] == new_record["内容"]

    # 重新导入可恢复两版指纹与 quotes
    reloaded = upload(client, task_table=exp["files"]["task_table"]["content"]).json()
    assert len(reloaded["history"]["deferred"]) == 2
    assert set(reloaded["history"]["quotes"].keys()) == {"M-1", key}
    assert reloaded["history"]["seen_count"] == 2  # M-1（两版）与 M-2 两个编号

    # 失败的分析不落账更正确认
    logs = app_factory(["坏 JSON", "还是坏 JSON"], max_model_calls=2)
    client3, fake3 = logs
    ws3 = upload(client3, task_table=exported_csv).json()
    wsid3 = ws3["workspace_id"]
    r = upload(client3, chat=chat_csv([new_record]), workspace_id=wsid3)
    rev3 = r.json()["revision"]
    r = post(client3, "/api/analyze", wsid3, rev3, confirm_corrections=["M-1"])
    assert r.status_code == 502
    state = client3.get(f"/api/workspaces/{wsid3}").json()
    assert state["revision"] == rev3
    assert state["changed_record_ids"] == ["M-1"]
    assert state["changed_records"]
    assert state["analysis"] is None


def test_related_reminder_confirm_undo_and_export(app_factory):
    client, _fake, wsid, rev = setup_deferred(app_factory, [model_response(decisions=[MERGE_DECISION])])
    r = post(client, "/api/analyze", wsid, rev)
    assert r.status_code == 200, r.text
    data = r.json()
    rev = data["revision"]
    dec = next(d for d in data["preview"]["decisions"] if d["origin"] == "current")
    assert dec["related_decision_id"] == "K1"
    assert len(data["preview"]["history"]["deferred"]) == 1

    # 确认新决定：写业务字段并收起旧提醒
    r = post(client, "/api/decisions", wsid, rev, decision_id=dec["id"], action="confirm")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    preview = out["preview"]
    tasks = {t["编号"]: t for t in preview["tasks"]}
    assert tasks["T-1"]["当前安排"] == "核查完成，结果已提交，待负责人确认验收"
    assert preview["history"]["deferred"] == []
    k1 = next(d for d in preview["decisions"] if d["id"] == "K1")
    k2 = next(d for d in preview["decisions"] if d["id"] == "K2")
    assert k1["state"] == "deferred" and k1["resolved_by"] == "K2"
    assert k2["resolved_reminders"] == ["K1"]
    assert out["resolved_reminder_ids"] == ["K1"]

    # 撤销：业务字段与旧提醒一并恢复
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="undo")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    preview = out["preview"]
    tasks = {t["编号"]: t for t in preview["tasks"]}
    assert tasks["T-1"]["当前安排"] == "开发中"
    assert [d["id"] for d in preview["history"]["deferred"]] == ["K1"]
    k1 = next(d for d in preview["decisions"] if d["id"] == "K1")
    k2 = next(d for d in preview["decisions"] if d["id"] == "K2")
    assert "resolved_by" not in k1
    assert "resolved_reminders" not in k2
    assert k2["state"] == "pending"

    # 再次确认并导出：旧提醒已收起，原话不再随下一次导出复制；7 列决策保留 resolved_by
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="confirm")
    rev = r.json()["revision"]
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    _h, rows = parse_export_csv(exp["files"]["task_table"]["content"])
    objs = [json.loads(row[6]) for row in rows]
    sheet = next(o["sheet"] for o in objs if "sheet" in o)
    assert sheet["quotes"] == {}
    t1 = next(o for o in objs if o["task_id"] == "T-1")
    k1s = next(d for d in t1["decisions"] if d["id"] == "K1")
    k2s = next(d for d in t1["decisions"] if d["id"] == "K2")
    assert k1s["state"] == "deferred" and k1s["resolved_by"] == "K2"
    assert k2s["state"] == "confirmed"
    md = exp["files"]["change_note"]["content"]
    assert "旧提醒" not in md  # markdown 不列出已收起提醒
    assert "阶段一进展" not in md

    reloaded = upload(client, task_table=exp["files"]["task_table"]["content"]).json()
    assert reloaded["history"]["deferred"] == []
    assert reloaded["history"]["quotes"] == {}
    k1r = next(d for d in reloaded["decisions"] if d["id"] == "K1")
    assert k1r["resolved_by"] == "K2"


def test_related_reminder_reject_keeps_old_reminder(app_factory):
    client, _fake, wsid, rev = setup_deferred(app_factory, [model_response(decisions=[MERGE_DECISION])])
    r = post(client, "/api/analyze", wsid, rev)
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="reject", reason="暂时不采纳")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    preview = out["preview"]
    assert [d["id"] for d in preview["history"]["deferred"]] == ["K1"]
    k1 = next(d for d in preview["decisions"] if d["id"] == "K1")
    assert "resolved_by" not in k1
    tasks = {t["编号"]: t for t in preview["tasks"]}
    assert tasks["T-1"]["当前安排"] == "开发中"
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    _h, rows = parse_export_csv(exp["files"]["task_table"]["content"])
    objs = [json.loads(row[6]) for row in rows]
    sheet = next(o["sheet"] for o in objs if "sheet" in o)
    assert set(sheet["quotes"].keys()) == {"M-1"}
    assert sheet["quotes"]["M-1"]["content"].startswith("T-1 改由周宁接手")


def test_related_reminder_defer_merges_into_same_reminder(app_factory):
    client, _fake, wsid, rev = setup_deferred(app_factory, [model_response(decisions=[MERGE_DECISION])])
    r = post(client, "/api/analyze", wsid, rev)
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="defer", reason="等负责人验收后再更新")
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    assert out["merged_into"] == "K1"
    assert out["merged_from"] == "K2"
    preview = out["preview"]
    assert [d["id"] for d in preview["decisions"]] == ["K1"]
    assert preview["counts"]["pending"] == 0
    deferred = preview["history"]["deferred"]
    assert len(deferred) == 1
    k1 = deferred[0]
    assert k1["id"] == "K1"
    assert k1["evidence_ids"] == ["M-1", "E-1"]
    assert k1["reason"] == "等负责人验收后再更新"
    assert "等客服核查结果" in k1["reason_history"]
    assert k1["summary"] == "依据客服核查更新进展"
    tasks = {t["编号"]: t for t in preview["tasks"]}
    assert tasks["T-1"]["当前安排"] == "开发中"

    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    _h, rows = parse_export_csv(exp["files"]["task_table"]["content"])
    objs = [json.loads(row[6]) for row in rows]
    sheet = next(o["sheet"] for o in objs if "sheet" in o)
    assert set(sheet["quotes"].keys()) == {"M-1", "E-1"}
    assert sheet["quotes"]["E-1"]["content"].startswith("已用客户样本核对")
    assert sheet["items"] == []
    md = exp["files"]["change_note"]["content"]
    assert "上批结转提醒" in md
    assert "等负责人验收后再更新" in md
    # 改进清单 08：保留原暂缓原因，但只作为原原因说明，不再多生成一条提醒
    assert "原暂缓原因：等客服核查结果" in md
    assert "本次暂缓原因：等负责人验收后再更新" in md

    reloaded = upload(client, task_table=exp["files"]["task_table"]["content"]).json()
    assert len(reloaded["history"]["deferred"]) == 1
    assert reloaded["history"]["deferred"][0]["id"] == "K1"
    assert set(reloaded["history"]["quotes"].keys()) == {"M-1", "E-1"}


def test_linked_reminder_validation_errors(app_factory):
    # 跨任务关联被拒绝
    bad_merge = {
        "task_id": "T-2",
        "summary": "错误关联",
        "changes": [{"field": "当前安排", "proposed": "被更新"}],
        "evidence_ids": ["E-1"],
        "reason": "尝试跨任务关联",
        "related_decision_id": "K1",
    }
    client, _fake, wsid, rev = setup_deferred(app_factory, [model_response(decisions=[bad_merge])])
    r = post(client, "/api/analyze", wsid, rev)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "不能跨任务合并" in r.json()["error"]["message"]
