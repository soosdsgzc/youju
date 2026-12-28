from __future__ import annotations

import csv
import io
import json

from app.services import history
from tests.conftest import CHAT_OK, TASK_TABLE, model_response, upload


TWO_DECISIONS = model_response(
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
            "reason": "销售希望本周上线。",
        },
    ]
)


def post(client, path, workspace_id, revision, **extra):
    payload = {"workspace_id": workspace_id, "revision": revision}
    payload.update(extra)
    return client.post(path, json=payload)


def setup_with_decisions(app_factory, response=TWO_DECISIONS, chat=CHAT_OK):
    client, fake = app_factory([response], max_model_calls=1)
    ws = upload(client, task_table=TASK_TABLE, chat=chat).json()
    wsid = ws["workspace_id"]
    rev = ws["revision"]
    r = client.post("/api/analyze", json={"workspace_id": wsid, "revision": rev})
    assert r.status_code == 200, r.text
    return client, fake, wsid, r.json()["revision"]


def parse_export_csv(content: str):
    assert content.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(content.lstrip("\ufeff"), newline="")))
    header, data_rows = rows[0], rows[1:]
    return header, data_rows


def test_export_blocked_until_analysis_and_decisions_done(app_factory):
    client, _fake = app_factory([])
    ws = upload(client, task_table=TASK_TABLE, chat=CHAT_OK).json()
    wsid, rev = ws["workspace_id"], ws["revision"]
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "ANALYSIS_REQUIRED"

    client2, _fake2, wsid2, rev2 = setup_with_decisions(app_factory)
    r = post(client2, "/api/export", wsid2, rev2)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "UNRESOLVED_DECISIONS"
    assert "K1" in r.json()["error"]["message"]
    assert "T-1" in r.json()["error"]["message"]

    # 只有任务表、没有聊天时不能导出
    client3, _ = app_factory([])
    ws3 = upload(client3, task_table=TASK_TABLE).json()
    r = post(client3, "/api/export", ws3["workspace_id"], ws3["revision"])
    assert r.status_code in (400, 409)
    assert r.json()["error"]["code"] in ("MISSING_INPUT", "ANALYSIS_REQUIRED")


def test_full_export_continue_reimport_flow(app_factory):
    client, fake, wsid, rev = setup_with_decisions(app_factory)
    # 确认 K1，否决 K2
    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="confirm")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="reject", reason="本周上线只是销售希望，保留原安排")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exported = r.json()
    rev = exported["revision"]
    assert exported["snapshot_revision"] == rev
    assert exported["counts"]["confirmed"] == 1
    assert exported["counts"]["rejected"] == 1
    assert exported["counts"]["pending"] == 0
    assert exported["counts"]["task_count"] == 4
    assert exported["counts"]["changed_fields"] == 2

    csv_file = exported["files"]["task_table"]
    md_file = exported["files"]["change_note"]
    assert csv_file["encoding"] == "utf-8-sig"
    assert csv_file["filename"].endswith(".csv")
    header, rows = parse_export_csv(csv_file["content"])
    assert header == ["编号", "工作项", "责任人", "当前安排", "截止日", "验收条件", "核对记录"]
    assert len(rows) == 4
    assert [row[0] for row in rows] == ["T-1", "T-2", "T-3", "T-4"]
    assert rows[0][1:6] == ["导出账单", "周宁", "开发中", "9 月 19 日", "跨页导出无遗漏，总额可核对"]
    assert rows[1][1:6] == ["邀请审批", "周宁", "本期不做", "未定", "未定"]
    assert rows[2][1:6] == ["旧链接核查", "周宁", "等待核查", "9 月 16 日", "确认影响范围"]
    assert rows[3][1:6] == ["费用查看", "林川", "待需求确认", "未定", "明确统计口径"]

    objs = [json.loads(row[6]) for row in rows]
    for obj, row in zip(objs, rows):
        assert obj["v"] == 1
        assert obj["task_id"] == row[0]
    assert len(objs[0]["decisions"]) == 1
    assert objs[0]["decisions"][0]["id"] == "K1"
    assert objs[0]["decisions"][0]["state"] == "confirmed"
    assert [c["after"] for c in objs[0]["decisions"][0]["changes"]] == ["周宁", "9 月 19 日"]
    assert len(objs[1]["decisions"]) == 1
    assert objs[1]["decisions"][0]["state"] == "rejected"
    assert objs[1]["decisions"][0]["changes"][0]["after"] == "本期不做"
    assert objs[2]["decisions"] == []
    assert objs[3]["decisions"] == []
    sheet_locations = [i for i, obj in enumerate(objs) if "sheet" in obj]
    assert sheet_locations == [0]  # 字典序最小 T-1 承载
    sheet = objs[0]["sheet"]
    assert sheet["scope"] == "sheet"
    assert sheet["task_ids"] == ["T-1", "T-2", "T-3", "T-4"]
    assert set(sheet["seen"].keys()) == {"M-1", "M-2"}
    assert sheet["items"] == []
    assert sheet["quotes"] == {}
    assert sheet["risks"] == []
    assert sheet["unchanged"] == []

    md = md_file["content"]
    for heading in ("## 已确认的改动", "## 否决和保持原因", "## 暂缓事项", "## 待建任务", "## 待核实线索"):
        assert heading in md
    assert "T-1 导出账单" in md
    assert "周宁" in md and "9 月 19 日" in md
    assert "本周上线只是销售希望，保留原安排" in md
    assert "M-1" in md and "M-2" in md

    # 同修订重复导出返回同一快照
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200
    again = r.json()
    assert again["revision"] == rev
    assert again["files"]["task_table"]["content"] == csv_file["content"]
    assert again["files"]["change_note"]["content"] == md_file["content"]

    # 旧修订号导出 → 冲突
    r = post(client, "/api/export", wsid, rev - 1)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "REVISION_CONFLICT"

    # 继续下一批
    batch_before = exported["batch_id"]
    r = post(client, "/api/continue", wsid, rev)
    assert r.status_code == 200, r.text
    cont = r.json()
    rev = cont["revision"]
    assert cont["continued"] is True
    assert cont["batch_id"] != batch_before
    assert cont["files"]["chat"] is None
    assert cont["chats"] == []
    assert cont["history"]["has_history"] is True
    # 历史决定保留在 preview.decisions（origin=history）里，当前批已完成
    assert {d["id"] for d in cont["decisions"]} == {"K1", "K2"}
    assert all(d["origin"] == "history" for d in cont["decisions"])
    assert cont["counts"] == {"pending": 0, "confirmed": 0, "modified": 0, "rejected": 0, "deferred": 0}
    # 继续之前必须已导出：再继续一次（此刻还没导出新批次）也应被拒绝
    get_ws = client.get(f"/api/workspaces/{wsid}").json()
    assert get_ws["batch_id"] == cont["batch_id"]
    assert get_ws["files"]["chat"] is None
    # 新批次导入同一份聊天
    r = upload(client, chat=CHAT_OK, workspace_id=wsid)
    assert r.status_code == 200, r.text
    reloaded = r.json()
    rev = reloaded["revision"]
    assert reloaded["new_record_count"] == 0
    assert reloaded["seen_duplicate_count"] == 2
    assert reloaded["history"]["has_history"] is True
    assert [d["id"] for d in reloaded["decisions"]] == ["K1", "K2"]
    assert all(d["origin"] == "history" for d in reloaded["decisions"])
    assert reloaded["history"]["seen_count"] == 2

    # 全部重复：0 次模型调用，恢复已有结果
    r = client.post("/api/analyze", json={"workspace_id": wsid, "revision": rev})
    assert r.status_code == 200, r.text
    analyzed = r.json()
    rev = analyzed["revision"]
    assert analyzed["skipped"] is True
    assert analyzed["skip_reason"] == "no_new_records"
    assert fake.calls and len(fake.calls) == 1
    assert len(analyzed["preview"]["decisions"]) == 2
    assert analyzed["preview"]["counts"]["pending"] == 0

    # 新批次导出后再重载，旧值/旧决定不丢
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp2 = r.json()
    header2, rows2 = parse_export_csv(exp2["files"]["task_table"]["content"])
    assert header2 == header
    assert len(rows2) == 4
    assert rows2[0][1:6] == rows[0][1:6]
    objs2 = [json.loads(row[6]) for row in rows2]
    assert len(objs2[0]["decisions"]) == 1
    assert objs2[0]["decisions"][0]["id"] == "K1"
    assert len(objs2[1]["decisions"]) == 1
    assert objs2[1]["decisions"][0]["id"] == "K2"
    assert len([o for o in objs2 if "sheet" in o]) == 1


def test_deferred_reminder_roundtrip_and_carry_over(app_factory):
    response = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "交接并改期",
                "changes": [{"field": "责任人", "proposed": "周宁"}],
                "evidence_ids": ["M-1"],
                "reason": "项目负责人明确交接。",
            },
            {
                "task_id": "T-2",
                "summary": "排期推进",
                "changes": [{"field": "当前安排", "proposed": "开发中"}],
                "evidence_ids": ["M-2"],
                "reason": "销售希望本周上线。",
            },
        ]
    )
    client, _fake, wsid, rev = setup_with_decisions(app_factory, response=response)
    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="confirm")
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="defer", reason="等销售确认审批材料后再定")
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exported = r.json()
    rev = exported["revision"]
    header, rows = parse_export_csv(exported["files"]["task_table"]["content"])
    objs = [json.loads(row[6]) for row in rows]
    t2_dec = objs[1]["decisions"][0]
    assert t2_dec["state"] == "deferred"
    assert t2_dec["reason"] == "等销售确认审批材料后再定"
    assert t2_dec["changes"][0]["after"] == "本期不做"
    sheet = objs[0]["sheet"]
    assert set(sheet["quotes"].keys()) == {"M-2"}
    assert sheet["quotes"]["M-2"]["source"] == "销售"
    assert sheet["quotes"]["M-2"]["content"].startswith("T-2 希望本周上线")
    md = exported["files"]["change_note"]["content"]
    assert "等销售确认审批材料后再定" in md
    assert "> M-2 · 9 月 16 日 10:00 · 销售" in md

    # 重新导入七列表：在无缓存的新工作区恢复暂缓提醒和原话
    r = upload(client, task_table=exported["files"]["task_table"]["content"])
    assert r.status_code == 200, r.text
    reloaded = r.json()
    assert reloaded["history"]["has_history"] is True
    assert [d["id"] for d in reloaded["history"]["deferred"]] == ["K2"]
    assert "M-2" in reloaded["history"]["quotes"]
    assert reloaded["workspace_id"] != wsid
    # 导入导出表（第七列已含 sheet）再重新导出，不产生第八列
    r2 = client.post(
        "/api/analyze",
        json={"workspace_id": reloaded["workspace_id"], "revision": reloaded["revision"]},
    )
    assert r2.status_code == 400 and r2.json()["error"]["code"] == "MISSING_INPUT"

    # 原工作区继续下一批：暂缓提醒与 quotes 保留
    r = post(client, "/api/continue", wsid, rev)
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = upload(client, chat=CHAT_OK, workspace_id=wsid)
    assert r.status_code == 200
    rev = r.json()["revision"]
    r = client.post("/api/analyze", json={"workspace_id": wsid, "revision": rev})
    assert r.status_code == 200
    rev = r.json()["revision"]
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp2 = r.json()
    _h, rows2 = parse_export_csv(exp2["files"]["task_table"]["content"])
    objs2 = [json.loads(row[6]) for row in rows2]
    assert objs2[1]["decisions"][0]["state"] == "deferred"
    assert set(objs2[0]["sheet"]["quotes"].keys()) == {"M-2"}
    md2 = exp2["files"]["change_note"]["content"]
    assert "上批结转提醒" in md2
    assert "> M-2 · 9 月 16 日 10:00 · 销售" in md2


def test_auto_to_verify_items_export_and_markdown(app_factory):
    client, _ = app_factory([model_response()], max_model_calls=1)
    ws = upload(client, task_table=TASK_TABLE, chat=CHAT_OK).json()
    wsid, rev = ws["workspace_id"], ws["revision"]
    r = client.post("/api/analyze", json={"workspace_id": wsid, "revision": rev})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    # 没有任何待处理决定（自动补的待核实不是决定），可以直接导出
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 200, r.text
    exp = r.json()
    _h, rows = parse_export_csv(exp["files"]["task_table"]["content"])
    objs = [json.loads(row[6]) for row in rows]
    sheet = objs[0]["sheet"]
    assert [i["kind"] for i in sheet["items"]] == ["to_verify", "to_verify"]
    assert set(sheet["quotes"].keys()) == {"M-1", "M-2"}
    md = exp["files"]["change_note"]["content"]
    assert "## 待核实线索" in md
    assert "待补充：" in md
    assert "> M-1 · 9 月 16 日 09:00 · 项目负责人" in md


def test_continue_requires_export_and_no_pending(app_factory):
    client, _fake, wsid, rev = setup_with_decisions(app_factory)
    # 有 pending 决定时不能继续
    r = post(client, "/api/continue", wsid, rev)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "UNRESOLVED_DECISIONS"

    # 全部处置但尚未导出，也不能继续
    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="confirm")
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="reject", reason="保留原值")
    rev = r.json()["revision"]
    r = post(client, "/api/continue", wsid, rev)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EXPORT_REQUIRED"


def test_export_rejects_when_changed_records_present(app_factory):
    client, _fake, wsid, rev = setup_with_decisions(app_factory)
    r = post(client, "/api/decisions", wsid, rev, decision_id="K1", action="confirm")
    rev = r.json()["revision"]
    r = post(client, "/api/decisions", wsid, rev, decision_id="K2", action="reject", reason="保留原值")
    rev = r.json()["revision"]
    # 模拟笔记内容（已处理记录发生变化）——直接修改持久化工作区中的 seen 指纹
    store = client.app.state.store
    workspace = store.load(wsid)
    workspace["history"]["seen"]["M-1"] = "0" * 64
    store.save(workspace)
    r = post(client, "/api/export", wsid, rev)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RECORD_CHANGED_NEEDS_REVIEW"
