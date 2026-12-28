from __future__ import annotations

from pathlib import Path

from app.core.config import Settings, load_settings
from app.services.analysis import load_prompt
from tests.conftest import TASK_TABLE, model_response, upload


def setup_with_chat(app_factory, chat: str, responses, max_calls=1):
    client, fake = app_factory(responses, max_model_calls=max_calls)
    ws = upload(client, task_table=TASK_TABLE, chat=chat).json()
    return client, fake, ws


def analyze(client, ws):
    return client.post("/api/analyze", json={"workspace_id": ws["workspace_id"], "revision": ws["revision"]})


A_LIKE_CHAT = (
    "编号,时间,来源,内容\n"
    "M-1,9 月 15 日 09:00,销售,客户说没有邀请审批他们就不想试用了。我觉得本周一定要做，先请周宁准备吧。\n"
    "M-2,9 月 15 日 10:00,项目负责人,邀请审批先别插进本期。请销售先确认审批人是谁、什么情况下需要审批；拿到材料后再决定排期。\n"
)

B_LIKE_COMMIT_CHAT = (
    "编号,时间,来源,内容\n"
    "M-1,9 月 16 日 09:20,销售,客户补充了邀请审批材料。目前还是希望本周上线，我昨晚已经跟他们说应该能赶上。\n"
    "M-2,9 月 16 日 10:00,项目负责人,材料收到了。本期依然不做，请销售纠正之前的时间承诺，后续排期另议。\n"
)

B_LIKE_PROGRESS_CHAT = (
    "编号,时间,来源,内容\n"
    "M-1,9 月 16 日 11:30,开发周宁,W-01 全部导出已经做完，自测通过。我先发测试版，跨页总额还需要客服拿客户样本核对。\n"
)


def test_internal_urge_is_not_external_commitment(app_factory):
    # 负例：A-03 类内部催促，原话没有对外承诺；模型写成“销售向客户承诺”应被通用语义护栏拒绝
    bad_response = model_response(
        risks=[
            {
                "task_id": "T-2",
                "summary": "销售向客户承诺本周做邀请审批，与负责人「本期不做」的决定存在分歧。",
                "evidence_ids": ["M-1", "M-2"],
                "next_action": "请销售纠正之前对客户的承诺。",
            }
        ]
    )
    client, _fake, ws = setup_with_chat(app_factory, A_LIKE_CHAT, [bad_response])
    r = analyze(client, ws)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "承诺" in r.json()["error"]["message"]
    state = client.get(f"/api/workspaces/{ws['workspace_id']}").json()
    assert state["revision"] == ws["revision"]
    assert state["risks"] == []

    # 正例：写成内部请求/意见与负责人决定的分歧，并列出待补充材料；保留本期不做、日期未定
    good_response = model_response(
        risks=[
            {
                "task_id": "T-2",
                "summary": "销售提出本周开发邀请审批的内部请求，与项目负责人「本期不做」的决定存在分歧。",
                "evidence_ids": ["M-1", "M-2"],
                "next_action": "按负责人要求由销售先确认审批人及触发场景，拿到材料后再决定排期。",
            }
        ],
        unchanged=[
            {
                "task_id": "T-2",
                "reason": "负责人明确本期不做，当前安排与截止日（未定）保持原样。",
                "evidence_ids": ["M-2"],
            }
        ],
    )
    client2, _fake2, ws2 = setup_with_chat(app_factory, A_LIKE_CHAT, [good_response])
    r = analyze(client2, ws2)
    assert r.status_code == 200, r.text
    data = r.json()
    risks = data["preview"]["risks"]
    assert len(risks) == 1
    assert "承诺" not in risks[0]["summary"]
    assert "内部请求" in risks[0]["summary"]
    tasks = {t["编号"]: t for t in data["preview"]["tasks"]}
    assert tasks["T-2"]["当前安排"] == "本期不做"
    assert tasks["T-2"]["截止日"] == "未定"


def test_explicit_external_communication_supports_commitment_reminder(app_factory):
    response = model_response(
        risks=[
            {
                "task_id": "T-2",
                "summary": "销售已向客户表达过本周上线的时间预期，与负责人「本期不做」的决定冲突，需要纠正之前的承诺。",
                "evidence_ids": ["M-1", "M-2"],
                "next_action": "销售向客户纠正时间承诺，后续排期另议。",
            }
        ]
    )
    client, _fake, ws = setup_with_chat(app_factory, B_LIKE_COMMIT_CHAT, [response])
    r = analyze(client, ws)
    assert r.status_code == 200, r.text
    risks = r.json()["preview"]["risks"]
    assert len(risks) == 1
    assert "承诺" in risks[0]["summary"]


def test_planned_action_is_not_written_as_completed(app_factory):
    # 负例：原话“我先发测试版”是计划，不是已发送；建议值写“已发测试版”应被拒绝
    bad = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "进展更新",
                "changes": [
                    {
                        "field": "当前安排",
                        "proposed": "全部导出开发完成，自测通过，已发测试版；跨页总额待客服用客户样本核对",
                    }
                ],
                "evidence_ids": ["M-1"],
                "reason": "开发报告了进展。",
            }
        ]
    )
    client, _fake, ws = setup_with_chat(app_factory, B_LIKE_PROGRESS_CHAT, [bad])
    r = analyze(client, ws)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "已完成动作" in r.json()["error"]["message"] or "已发" in r.json()["error"]["message"]
    assert client.get(f"/api/workspaces/{ws['workspace_id']}").json()["decisions"] == []

    # 正例：只写已经发生的开发完成与自测通过，保留待核对
    good = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "客观进展：开发完成并自测通过，跨页总额待客服核对",
                "changes": [
                    {
                        "field": "当前安排",
                        "proposed": "全部导出开发完成，自测通过，跨页总额待客服用客户样本核对",
                    }
                ],
                "evidence_ids": ["M-1"],
                "reason": "原文说全部导出已经做完、自测通过，跨页总额仍待客服核对。",
                "uncertain_points": ["尚不能证明测试版已经发出或已通过验收"],
            }
        ]
    )
    client2, _fake2, ws2 = setup_with_chat(app_factory, B_LIKE_PROGRESS_CHAT, [good])
    r = analyze(client2, ws2)
    assert r.status_code == 200, r.text
    dec = r.json()["preview"]["decisions"][0]
    proposed = dec["changes"][0]["proposed"]
    assert "已发" not in proposed
    assert "自测通过" in proposed
    assert "待客服用客户样本核对" in proposed

    # 正例：如需保留测试版信息，只能写成计划发送
    plan = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "客观进展：开发完成并自测通过，计划发送测试版，跨页总额待核对",
                "changes": [
                    {
                        "field": "当前安排",
                        "proposed": "全部导出开发完成，自测通过，计划发送测试版；跨页总额待客服用客户样本核对",
                    }
                ],
                "evidence_ids": ["M-1"],
                "reason": "原文说先发测试版，这是下一步计划。",
                "uncertain_points": ["尚未证实测试版已发出"],
            }
        ]
    )
    client3, _fake3, ws3 = setup_with_chat(app_factory, B_LIKE_PROGRESS_CHAT, [plan])
    r = analyze(client3, ws3)
    assert r.status_code == 200, r.text
    proposed = r.json()["preview"]["decisions"][0]["changes"][0]["proposed"]
    assert "计划发送测试版" in proposed
    assert "已发" not in proposed


def test_self_test_pass_is_not_formal_acceptance(app_factory):
    response = model_response(
        decisions=[
            {
                "task_id": "T-1",
                "summary": "记录自测通过后的状态",
                "changes": [{"field": "当前安排", "proposed": "自测通过，验收通过"}],
                "evidence_ids": ["M-1"],
                "reason": "开发说自测通过。",
            }
        ]
    )
    client, _fake, ws = setup_with_chat(app_factory, B_LIKE_PROGRESS_CHAT, [response])
    r = analyze(client, ws)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "已验收" in r.json()["error"]["message"]


def test_prompt_v4_exists_and_is_default():
    settings = load_settings()
    assert settings.prompt_version == "v4"
    prompt = load_prompt(settings)
    for phrase in (
        "个人意愿",
        "内部催促",
        "对外承诺",
        "计划执行",
        "已经执行",
        "正式验收",
        "自测通过",
        "action_updates",
        "同号更正",
        "待核实",
    ):
        assert phrase in prompt
    # 旧版本保留用于对照/回退
    for version in ("v1", "v2", "v3"):
        assert (Path(settings.prompt_dir) / f"review_{version}.txt").is_file()
