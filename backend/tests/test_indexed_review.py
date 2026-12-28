"""模型标签协议的离线验证，使用不同于验收样例的文件、编号和内容。"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.services import indexed_review
from app.services.model_client import ModelCallResult
from app.services.validation import ProposalValidationError
from tests.authorized import owner_client
from tests.conftest import model_response, upload

TABLE = (
    "编号,工作项,责任人,当前安排,截止日,验收条件\n"
    "I-20,优化检索,王安,待排期,未定,手动复查\n"
    "I-2,仓库盘点,徐青,同步中,12 月 22 日,区域一致\n"
    "QA-8,批量入库,宋雨,本期不做,未定,保留清单\n"
)
CHAT_HEADER = "编号,时间,来源,内容\n"
TRANSFER = "徐青今天请假到 25 日。I-2 改由梁帆接手，交付日调整到 23 日。验收条件不变。"
PROGRESS = "I-2 已经做完，自测通过。我先发测试版，数量还需要运营拿样本核对。"
CHAT = CHAT_HEADER + (f"X-8,12 月 20 日,项目负责人,{TRANSFER}\nP-1,12 月 20 日,同事梁帆,{PROGRESS}\n")


class Stub:
    supports_indexed_review = True

    def __init__(self, answers):
        self.calls = []
        self.answers = iter(answers)

    def complete(self, messages):
        self.calls.append(messages)
        result = next(self.answers)
        if isinstance(result, Exception):
            raise result
        return ModelCallResult(
            content=json.dumps(result, ensure_ascii=False),
            duration_ms=13,
            cost=0.05,
            usage={"input_tokens": 123, "output_tokens": 20, "reasoning_tokens": 8},
            request_id=f"trial{len(self.calls)}",
        )


def analyze(tmp_path, answers, chat=CHAT, **kwargs):
    stub = Stub(answers)
    settings = Settings(data_dir=tmp_path, **kwargs)
    with owner_client(create_app(settings=settings, model_client=stub)) as client:
        ws = upload(client, task_table=TABLE, chat=chat).json()
        params = {field: ws[field] for field in ("workspace_id", "revision")}
        result = client.post("/api/analyze", json=params)
        saved = client.get(f"/api/workspaces/{ws['workspace_id']}").json()
        assert saved["tasks"] == ws["tasks"]
        if result.status_code == 200:
            again = client.post("/api/analyze", json={**params, "revision": saved["revision"]})
            assert again.json()["skip_reason"] == "cached_analysis"
    return stub, result, saved


def test_preserves_authority_and_grouping_and_does_not_call_again(tmp_path):
    stub, response, saved = analyze(tmp_path, [{"r": "改进"}])
    assert response.status_code == 200
    assert len(stub.calls) == 1
    sent = json.loads(stub.calls[0][1]["content"])
    assert sent["消息"][1] == ["I-2", "12 月 20 日", "同事梁帆", PROGRESS]
    assert all(len(row) == 6 for row in sent["任务"])
    assert "核对记录" not in stub.calls[0][1]["content"]
    assert saved["analysis"]["review_mode"] == "indexed"
    assert not saved["analysis"]["auto_items_added"]
    a, b = saved["decisions"]
    assert a["task_id"] == b["task_id"] == "I-2"
    assert a["state"] == b["state"] == "pending"
    assert not saved["can_export"]
    assert [d["evidence_ids"] for d in [a, b]] == [["X-8"], ["P-1"]]
    assert [(v["field"], v["proposed"]) for v in a["changes"]] == [
        ("责任人", "梁帆"),
        ("截止日", "12 月 23 日"),
    ]
    assert all(v["evidence_ids"] == ["X-8"] and v["after"] == v["before"] for v in a["changes"])
    assert b["changes"][0]["field"] == "当前安排"
    assert "计划发测试版" in b["changes"][0]["proposed"] and "自测通过" in b["changes"][0]["proposed"]
    assert "已发" not in b["summary"] and "已验收" not in b["summary"]
    assert [(a["owner"], a["evidence_ids"]) for a in saved["actions"]] == [("运营", ["P-1"])]


@pytest.mark.parametrize(
    "bad",
    [
        {"r": "改"},
        {"r": "进改"},
        {"r": "改改"},
        {"r": "改进", "s": [True]},
        {"r": "改进", "s": [9]},
        {"r": "改疑"},
        {"r": "改进", "fields": {"责任人": "他人"}},
        {"r": ["2改", None]},
        {"r": "2改"},
        {},
    ],
)
def test_invalid_or_mismatched_indices_fail_closed(tmp_path, bad):
    stub, response, saved = analyze(tmp_path, [bad], max_model_calls=1)
    assert response.status_code == 502 and response.json()["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert saved["analysis"] is None and not saved["decisions"] and not saved["actions"]
    assert len(stub.calls) == 1


def test_only_one_full_retry_counts_both_calls_and_discards_partial_output(tmp_path):
    repaired = model_response(
        risks=[{"task_id": "I-2", "summary": "再次核对盘点计划", "evidence_ids": ["P-1", "X-8"]}]
    )
    stub, response, saved = analyze(tmp_path, [{"r": "改疑"}, repaired])
    assert response.status_code == 200
    assert len(stub.calls) == 2
    assert "消息" in json.loads(stub.calls[0][1]["content"])
    assert "new_records" in json.loads(stub.calls[1][1]["content"])
    assert len(stub.calls[1]) == 2
    assert not saved["decisions"] and len(saved["risks"]) == 1
    a = saved["analysis"]
    assert a["review_mode"] == "full_retry" and a["calls"] == 2 and a["retries"] == 1
    assert (a["input_tokens"], a["output_tokens"], a["reasoning_tokens"]) == (246, 40, 16)
    assert a["cost"] == 0.1 and a["duration_ms"] == 26


def test_transport_failure_does_not_switch_or_retry(tmp_path):
    stub, response, saved = analyze(tmp_path, [AppError("MODEL_TIMEOUT", "模拟超时", 504)])
    assert response.status_code == 504 and len(stub.calls) == 1
    assert saved["analysis"] is None and not saved["decisions"]


@pytest.mark.parametrize(
    "msg",
    [
        "I-2 已验收，允许上线。",
        "I-2 验收条件改为两次复核。",
        "I-2 和 I-20 均改由何明负责。",
        "如果同意，I-2 改由梁帆负责。",
        "I-2 是否已经由梁帆接手？",
        "I-2 改由何明负责。原来 I-20 已改由唐明负责。",
        "更正 I-2 昨天的安排，改由何明负责。",
        "I-2 的截止日调整到 30 日？",
        "新增任务，跟进活动。",
    ],
)
def test_complex_cases_go_directly_to_full_review(tmp_path, msg):
    chat = CHAT_HEADER + f"X-6,12 月 22 日,项目负责人,{msg}\n"
    stub, response, saved = analyze(tmp_path, [model_response()], chat=chat)
    assert response.status_code == 200 and len(stub.calls) == 1
    assert saved["analysis"]["review_mode"] == "full"
    assert json.loads(stub.calls[0][1]["content"])["new_records"][0]["内容"] == msg


def payload_for(*contents):
    items = []
    for n, (source, text) in enumerate(contents, 1):
        items.append(
            {"编号": f"g{n}", "时间": "12 月 4 日", "来源": source, "内容": text, "evidence_key": f"k{n}"}
        )
    return {
        "tasks": [
            {
                "编号": "Z-76",
                "工作项": "报修登记",
                "责任人": "赵文",
                "当前安排": "未排期",
                "截止日": "12 月 24 日",
                "验收条件": "可用",
            }
        ],
        "open_actions": [
            {
                "action_id": "F51",
                "task_id": "Z-76",
                "summary": "补充报修登记资料",
                "owner": "商务",
                "due": "未定",
            }
        ],
        "new_records": items,
        "related_deferred": [],
    }


def test_open_actions_are_proposals_with_original_evidence_keys():
    payload = payload_for(
        ("商务", "客户青藤补充了登记资料，已附上。我昨天已经跟他们说12日上线。资料：维修人员可见。"),
        ("项目负责人", "客户青藤资料收到了。Z-76 本期不排，请商务纠正上线承诺。"),
        ("顾问", "客户红叶确认仍需按区域汇总。客户银杏暂缓采购。"),
    )
    assert indexed_review.prepare(payload, Settings())
    decoded = indexed_review.decode('{"r":"诺收留需"}', payload)
    assert not decoded.decisions
    assert decoded.risks[0].evidence_ids == ["k1", "k2"]
    assert decoded.actions[0].owner == "商务" and decoded.actions[0].evidence_ids == ["k2"]
    assert decoded.action_updates[0].action_id == "F51"
    assert decoded.action_updates[0].evidence_ids == ["k1", "k2"]
    assert (
        len(decoded.items) == 3
        and "红叶" in decoded.items[1].summary
        and "银杏" not in decoded.items[1].summary
    )
    assert decoded.unchanged[0].task_id == "Z-76"
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"诺留需"}', payload)


@pytest.mark.parametrize(
    "mismatch",
    ["客户海鸟资料收到了", "客户青藤资料还没收到", "客户青藤资料仅部分收到", "预计客户青藤资料收到了"],
)
def test_no_unsupported_receipt(mismatch):
    payload = payload_for(
        ("商务", "客户青藤补充了登记资料，已附上。我昨天已经跟他们说12日上线。"),
        ("项目负责人", mismatch + "。Z-76 本期不排，请商务纠正上线承诺。"),
    )
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"诺收留"}', payload)


@pytest.mark.parametrize(
    "msg",
    [
        "Z-76 不改由李玲负责。",
        "Z-76 希望交付日调整到 8 日。",
        "Z-76 改由唐雨接手，截止日另议。",
        "Z-76 交付日改为 23 日，责任人换成阿羽。",
        "Z-76 交付日改为 25 日。Z-8 改由风云负责。",
        "Z-76 交付日改为 8 日。验收条件仍然需要客户批准。",
    ],
)
def test_never_partial_handoff(msg):
    p = payload_for(("项目负责人", msg))
    assert indexed_review.prepare(p, Settings()) is None


def test_unassigned_customer_request_stays_an_item():
    p = payload_for(("顾问", "客户银杏暂缓采购，明年再谈。"))
    assert indexed_review.prepare(p, Settings())
    result = indexed_review.decode('{"r":"需"}', p)
    assert len(result.items) == 1 and "客户银杏" in result.items[0].summary
    assert not result.decisions and not result.actions and not result.action_updates
    explicit = payload_for(("顾问", "Z-76 客户银杏暂缓采购。"))
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"需"}', explicit)


@pytest.mark.parametrize(
    "content",
    [
        '{"r":"收"}',
        '{"r":"进"}',
        '{"r":"诺"}',
        '{"r":"疑","r":"改"}',
        '{"r":"改","s":[]}',
    ],
)
def test_ambiguous_responses_are_not_used(content):
    p = payload_for(("项目负责人", "Z-76 交付日改为 18 日。"))
    with pytest.raises(ProposalValidationError):
        indexed_review.decode(content, p)


def test_deferred_corrections_legacy_modes_and_payload_limits():
    p = payload_for(("项目负责人", "Z-76 交付日改为 18 日。"))
    config = Settings()
    assert indexed_review.prepare(p, config)
    for settings in [
        replace(config, indexed_review=False),
        replace(config, glm_reasoning_effort="default"),
        replace(config, prompt_version="v3"),
        replace(config, model="another"),
    ]:
        assert indexed_review.prepare(p, settings) is None
    assert not indexed_review.prepare({**p, "related_deferred": [{}]}, config)
    assert not indexed_review.prepare({**p, "tasks": p["tasks"] * 10}, config)
    assert not indexed_review.prepare({**p, "new_records": p["new_records"] * 9}, config)
    p["new_records"][0]["corrects_previous_version"] = True
    assert not indexed_review.prepare(p, config)


@pytest.mark.parametrize("day", ["11 月 31 日", "4 月 32 日", "35 日", "00 日", "13 月 1 日"])
def test_no_invalid_dates(day):
    p = payload_for(("项目负责人", "Z-76 交付日改为 " + day + "。"))
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"改"}', p)


def test_each_receipt_and_instruction_has_its_own_label_but_original_evidence():
    sales = "客户青藤补充了登记资料，已附上。我昨天已经跟他们说12日上线。"
    receipt = "客户青藤资料收到了。"
    schedule = "Z-76 本期不排，请商务纠正上线承诺。"
    p = payload_for(("顾问", "客户红叶暂缓采购。"), ("项目负责人", receipt + schedule), ("商务", sales))
    sent = json.loads(indexed_review.prepare(p, Settings())[1]["content"])
    assert [(r[0], r[-1]) for r in sent["消息"]] == [
        ("-", "客户红叶暂缓采购。"),
        ("Z-76", receipt),
        ("Z-76", schedule),
        ("Z-76", sales),
    ]
    parsed = indexed_review.decode('{"r":"需收留诺"}', p)
    assert parsed.action_updates[0].evidence_ids == ["k3", "k2"]
    assert parsed.unchanged[0].evidence_ids == ["k2"]
    assert parsed.items[0].evidence_ids == ["k1"]
    for bad in [
        "需进留诺",
        "需留收诺",
        "需收留诺收",
        "需收留",
        "需收留进",
        "需收留需",
        "改收留诺",
        "需留留诺",
    ]:
        with pytest.raises(ProposalValidationError):
            indexed_review.decode(json.dumps({"r": bad}), p)


def test_ambiguous_document_actions_or_indirect_clients_go_straight_to_full():
    sales = "客户青藤补充了登记资料，已附上。我昨天已经跟他们说12日上线。"
    lead = "客户青藤资料收到了。Z-76 本期不排，请商务纠正上线承诺。"
    p = payload_for(("商务", sales), ("项目负责人", lead))
    assert indexed_review.prepare(p, Settings())
    p["open_actions"].append({**p["open_actions"][0], "action_id": "Other"})
    assert not indexed_review.prepare(p, Settings())
    assert not indexed_review.prepare(payload_for(("商务", sales)), Settings())
    assert not indexed_review.prepare(
        payload_for(("商务", sales), ("项目负责人", lead), ("项目负责人", lead)), Settings()
    )
    assert not indexed_review.prepare(
        payload_for(("商务", sales), ("项目负责人", lead.replace("青藤", "银杏"))), Settings()
    )


@pytest.mark.parametrize("role", ["收留", "诺", "留", "需", "收", "改进", "进改", "进 "])
def test_cannot_assign_wrong_roles_to_a_single_progress_report(role):
    p = payload_for(("开发王丹", "Z-76 已完成自测。"))
    assert indexed_review.prepare(p, Settings())
    with pytest.raises(ProposalValidationError):
        indexed_review.decode(json.dumps({"r": role}), p)


def test_only_explain_unchanged_when_prior_evidence_customers_and_topic_match():
    p = payload_for(("业务", "客户青藤确认仍需按城市区域汇总订单。客户红叶暂缓。"))
    p["tasks"][0]["工作项"] = "按区域汇总订单"
    items = [
        {"summary": "客户青藤希望能分地区整理", "evidence_ids": ["m1"]},
        {"summary": "客户红叶提出按季度处理", "evidence_ids": ["m2"]},
    ]
    old = {"task_id": "Z-76", "evidence_ids": ["m1", "m2"]}
    prior = {"items": items, "unchanged": [old]}

    def review(previous):
        result = indexed_review.decode('{"r":"需"}', p, previous)
        assert len(result.items) == 2 and not result.decisions and not result.actions
        return result.unchanged

    sent = indexed_review.prepare(p, Settings())
    assert sent and "分地区整理" not in sent[1]["content"]
    (kept,) = review(prior)
    assert kept.task_id == "Z-76" and kept.evidence_ids == ["k1"]
    assert not review({})
    assert not review({**prior, "items": [items[0], {**items[1], "state": "closed"}]})
    assert not review({**prior, "unchanged": [{**old, "evidence_ids": ["m1"]}]})
    assert not review({**prior, "unchanged": [old, {**old, "task_id": "Z-16"}]})
    assert not review({**prior, "items": [{**items[0], "summary": "客户雪松提出按季度处理"}, items[1]]})
    p["tasks"][0]["工作项"] = "批量发票下载"
    assert not review(prior)


def test_developer_note_about_a_deadline_is_not_a_plain_progress_update():
    p = payload_for(("开发同事", "Z-76 已延后交付，具体交期再议。"))
    assert indexed_review.prepare(p, Settings()) is None


def test_reported_past_action_not_rewritten_as_plan():
    p = payload_for(("开发同事", "Z-76 自测通过。我先发了测试版。"))
    assert indexed_review.prepare(p, Settings())
    result = indexed_review.decode('{"r":"进"}', p)
    assert "先发了" in result.decisions[0].changes[0].proposed
    assert "计划" not in result.decisions[0].summary


@pytest.mark.parametrize(
    "summary, owner",
    [
        ("拿到报修登记资料后转发给客户", "商务"),
        ("收齐资料后制作清单", "商务"),
        ("审核报修登记资料", "商务"),
        ("补充报修登记资料", "服务经理"),
    ],
)
def test_receipt_does_not_complete_someone_elses_work_or_later_steps(summary, owner):
    p = payload_for(
        ("商务", "客户青藤补充了登记资料，已附上。我昨天已经跟他们说12日上线。"),
        ("项目负责人", "客户青藤资料收到了。Z-76 本期不排，请商务纠正上线承诺。"),
    )
    p["open_actions"][0].update(owner=owner, summary=summary)
    assert indexed_review.prepare(p, Settings()) is None
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"诺收留"}', p)


@pytest.mark.parametrize(
    "messages",
    [
        [("项目负责人", "I-2 交付日改为 32 日。")],
        [("项目负责人", "I-2 交付日改为 22 日。")],
        [("项目负责人", "I-2 交期改到 26 日。"), ("项目负责人", "I-2 交期改到 27 日。")],
        [("同事李明", "I-2 已完成自测。"), ("同事小李", "I-2 复测还有问题。")],
        [("同事张帆", "I-2 已通知负责人。")],
        [("同事小张", "客户青藤需要客服核对款项。")],
        [("项目负责人", "I-2 按原安排。"), ("同事潘明", "I-2 已经做完。")],
    ],
)
def test_unrepresentable_batches_skip_the_extra_round_trip(tmp_path, messages):
    chat = CHAT_HEADER + "".join(
        f"C-{i},12 月 20 日,{source},{txt}\n" for i, (source, txt) in enumerate(messages, 1)
    )
    stub, response, saved = analyze(tmp_path, [model_response()], chat=chat)
    assert response.status_code == 200 and len(stub.calls) == 1
    assert "new_records" in json.loads(stub.calls[0][1]["content"])
    assert saved["analysis"]["review_mode"] == "full"


def test_existing_action_completion_requires_full_comparison():
    p = payload_for(("同事赵文", "Z-76 已经提供报修登记资料。"))
    assert not indexed_review.prepare(p, Settings())


def test_one_character_array_matches_the_same_labels_without_another_request(tmp_path):
    stub, response, saved = analyze(tmp_path, [{"r": ["改", "进"]}])
    assert response.status_code == 200 and len(stub.calls) == 1
    assert saved["analysis"]["review_mode"] == "indexed"
    assert len(saved["decisions"]) == 2 and not saved["can_export"]


def test_receipt_with_no_old_actions_does_not_close_or_schedule_anything():
    p = payload_for(
        ("商务", "客户青藤补充了登记资料，已附上。我昨天已经跟他们说12日上线。"),
        ("项目负责人", "客户青藤资料收到了。Z-76 本期不排，请商务纠正上线承诺。"),
    )
    p["open_actions"] = []
    assert indexed_review.prepare(p, Settings())
    parsed = indexed_review.decode('{"r":"诺收留"}', p)
    assert not parsed.action_updates and not parsed.decisions
    assert parsed.risks[0].evidence_ids == ["k1", "k2"]
    assert parsed.unchanged[0].task_id == "Z-76"
    assert parsed.actions[0].owner == "商务"
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"诺留"}', p)


@pytest.mark.parametrize("lead", ["客户银杏资料收到了", "客户青藤资料仅部分收到", "预计客户青藤资料收到了"])
def test_fresh_tables_still_require_same_client_and_completed_receipt(lead):
    p = payload_for(
        ("商务", "客户青藤补充了登记资料，已附上。我已经跟他们说12日上线。"),
        ("项目负责人", f"{lead}。Z-76 本期不排，请商务纠正上线承诺。"),
    )
    p["open_actions"] = []
    assert not indexed_review.prepare(p, Settings())
    with pytest.raises(ProposalValidationError):
        indexed_review.decode('{"r":"诺收留"}', p)
