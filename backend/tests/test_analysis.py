from __future__ import annotations

import csv
import io
import json

from app.core.errors import AppError
from tests.conftest import CHAT_OK, TASK_TABLE, decision_obj, model_response, upload


def setup_ws(client, table=TASK_TABLE, chat=CHAT_OK):
    r = upload(client, task_table=table, chat=chat)
    assert r.status_code == 200, r.text
    return r.json()


def analyze(client, ws, revision=None, **extra):
    payload = {"workspace_id": ws, "revision": revision if revision is not None else 1}
    payload.update(extra)
    return client.post("/api/analyze", json=payload)


def test_analyze_happy_path_and_cached(app_factory):
    responses = [
        model_response(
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
                    "uncertain_points": ["验收条件是否仍有效待确认"],
                }
            ],
            risks=[
                {
                    "task_id": "T-2",
                    "summary": "销售希望本周上线，但本期不做。",
                    "evidence_ids": ["M-2"],
                    "next_action": "请销售纠正时间预期",
                }
            ],
        )
    ]
    client, fake = app_factory(responses)
    ws = setup_ws(client)["workspace_id"]

    r = analyze(client, ws, 1)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["skipped"] is False
    assert data["decisions_added"] == ["K1"]
    assert data["risks_added"] == ["R1"]
    assert data["analysis"]["status"] == "completed"
    assert data["analysis"]["model"] == "glm-5.3-flash"
    assert data["analysis"]["prompt_version"] == "v4"
    assert data["analysis"]["calls"] == 1
    assert data["analysis"]["retries"] == 0
    assert data["analysis"]["input_tokens"] == 100
    assert data["analysis"]["output_tokens"] == 50
    preview = data["preview"]
    assert preview["revision"] == 2
    assert preview["counts"]["pending"] == 1
    assert preview["can_export"] is False
    dec = next(d for d in preview["decisions"] if d["id"] == "K1")
    assert dec["origin"] == "current"
    assert dec["state"] == "pending"
    assert dec["changes"][0] == {
        "field": "责任人",
        "before": "林川",
        "proposed": "周宁",
        "after": "林川",
    }
    assert dec["changes"][1]["before"] == "9 月 18 日"
    assert dec["changes"][1]["proposed"] == "9 月 19 日"
    assert dec["uncertain_points"] == ["验收条件是否仍有效待确认"]
    assert len(preview["risks"]) == 1
    assert preview["risks"][0]["origin"] == "current"
    assert preview["items"] == []
    # 预览中的有效值尚未改变（待处理）
    assert preview["tasks"][0]["责任人"] == "林川"

    assert len(fake.calls) == 1
    system_msg, user_msg = fake.calls[0]
    assert system_msg["role"] == "system"
    assert "青禾任务核对台" in system_msg["content"]
    sent = json.loads(user_msg["content"])
    assert set(sent.keys()) == {"prompt_version", "tasks", "new_records", "related_deferred", "open_actions"}
    assert len(sent["tasks"]) == 4
    assert all(set(t.keys()) == {"编号", "工作项", "责任人", "当前安排", "截止日", "验收条件"} for t in sent["tasks"])
    assert [r["编号"] for r in sent["new_records"]] == ["M-1", "M-2"]
    assert sent["related_deferred"] == []
    assert "sheet" not in user_msg["content"]
    assert "seen" not in user_msg["content"]

    # 重复点击：直接返回已有结果，不再调用模型
    r2 = analyze(client, ws, 2)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["skipped"] is True
    assert d2["skip_reason"] == "cached_analysis"
    assert d2["revision"] == 2
    assert len(fake.calls) == 1
    assert d2["decisions_added"] == []




def test_analyze_retry_then_success(app_factory):
    good = model_response(
        decisions=[decision_obj("T-1", "责任人", "周宁", evidence=["M-1"])],
        unchanged=[{"task_id": "T-2", "reason": "销售希望不构成排期", "evidence_ids": ["M-2"]}],
    )
    client, fake = app_factory(["这不是 JSON", good])
    ws = setup_ws(client)["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["analysis"]["calls"] == 2
    assert data["analysis"]["retries"] == 1
    assert data["decisions_added"] == ["K1"]
    assert data["unchanged_added"] == 1
    assert len(fake.calls) == 2
    assert len(fake.calls[1]) == 4
    assert "上一次返回没有通过校验" in fake.calls[1][3]["content"]


def test_analyze_retry_exhausted_keeps_state(app_factory):
    client, fake = app_factory(["不是 JSON", "仍然不是 JSON"])
    ws = setup_ws(client)["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert len(fake.calls) == 2
    state = client.get(f"/api/workspaces/{ws}").json()
    assert state["revision"] == 1
    assert state["decisions"] == []
    assert state["analysis"] is None
    assert state["new_record_count"] == 2
    assert state["files"]["task_table"]["task_count"] == 4


def test_analyze_model_errors_do_not_mutate(app_factory):
    client, _ = app_factory([AppError("MODEL_TIMEOUT", "模型调用超时（90 秒内没有响应），请稍后重试；已保留上传内容和已确认决定。", 504)])
    ws = setup_ws(client)["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 504
    assert r.json()["error"]["code"] == "MODEL_TIMEOUT"
    assert client.get(f"/api/workspaces/{ws}").json()["revision"] == 1

    client2, _ = app_factory([RuntimeError("internal secret detail")])
    ws2 = setup_ws(client2)["workspace_id"]
    r2 = analyze(client2, ws2, 1)
    assert r2.status_code == 502
    assert r2.json()["error"]["code"] == "MODEL_ERROR"
    assert "internal secret detail" not in r2.json()["error"]["message"]
    assert client2.get(f"/api/workspaces/{ws2}").json()["revision"] == 1


def test_analyze_validation_failures(app_factory):
    bad_decisions = [
        decision_obj("T-9", "责任人", "周宁", evidence=["M-1"]),
        {
            "task_id": "T-1",
            "summary": "改工作项",
            "changes": [{"field": "工作项", "proposed": "换个名字"}],
            "evidence_ids": ["M-1"],
            "reason": "x",
        },
        decision_obj("T-1", "责任人", "周宁", evidence=["M-999"]),
        decision_obj("T-1", "责任人", "林川", evidence=["M-1"]),
        {
            "task_id": "T-1",
            "summary": "把验收条件改成已验收",
            "changes": [{"field": "验收条件", "proposed": "已验收"}],
            "evidence_ids": ["M-1"],
            "reason": "想写已验收",
        },
    ]
    for decision in bad_decisions:
        client, _ = app_factory([model_response(decisions=[decision])], max_model_calls=1)
        ws = setup_ws(client)["workspace_id"]
        r = analyze(client, ws, 1)
        assert r.status_code == 502, (decision, r.text)
        assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
        state = client.get(f"/api/workspaces/{ws}").json()
        assert state["revision"] == 1
        assert state["decisions"] == []

    # 同字段两个不同候选
    response = model_response(
        decisions=[
            decision_obj("T-1", "责任人", "周宁", evidence=["M-1"]),
            decision_obj("T-1", "责任人", "乐安", evidence=["M-1"]),
        ]
    )
    client, _ = app_factory([response], max_model_calls=1)
    ws = setup_ws(client)["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 502
    assert "同一字段出现多条候选" in r.json()["error"]["message"]


def test_acceptance_claim_requires_project_lead_evidence(app_factory):
    chat = CHAT_OK + "M-3,9 月 16 日 11:00,项目负责人,T-1 两项验收条件都已核实，我确认验收通过。请把验收条件改为已验收。\n"
    response = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "记录验收通过",
                "changes": [{"field": "验收条件", "proposed": "已验收"}],
                "evidence_ids": ["M-3"],
                "reason": "项目负责人明确说验收通过。",
                "acceptance_claim": True,
            }
        ],
        unchanged=[
            {"task_id": "T-2", "reason": "销售希望不构成排期", "evidence_ids": ["M-2"]}
        ],
    )
    client, _ = app_factory([response], max_model_calls=1)
    ws = setup_ws(client, chat=chat)["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 200, r.text
    dec = r.json()["preview"]["decisions"][0]
    assert dec["acceptance_claim"] is True
    assert dec["requires_acceptance_confirmation"] is True
    # M-1 未被引用，自动补待核实
    assert r.json()["analysis"]["auto_items_added"] == 1


def test_unexplained_new_records_auto_to_verify(app_factory):
    client, _ = app_factory([model_response()], max_model_calls=1)
    ws = setup_ws(client)["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["items_added"] == ["G1", "G2"]
    assert data["analysis"]["auto_items_added"] == 2
    items = data["preview"]["items"]
    assert [i["kind"] for i in items] == ["to_verify", "to_verify"]
    assert all(i["auto_generated"] is True for i in items)
    assert {i["evidence_ids"][0] for i in items} == {"M-1", "M-2"}






def test_analyze_input_errors(app_factory):
    client, _ = app_factory([])
    ws = upload(client, task_table=TASK_TABLE).json()["workspace_id"]
    r = analyze(client, ws, 1)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "MISSING_INPUT"

    ws2 = setup_ws(client)["workspace_id"]
    r = analyze(client, ws2, 1, prompt_version="v1")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "PROMPT_VERSION_MISMATCH"

    r = analyze(client, ws2, 99)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "REVISION_CONFLICT"
