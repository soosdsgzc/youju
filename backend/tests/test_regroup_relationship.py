from __future__ import annotations

import copy

import pytest

from app.core.errors import AppError
from app.schemas.api import (
    DecisionRequest,
    RegroupChange,
    RegroupGroup,
    RegroupRequest,
    RelationshipRequest,
)
from app.services import decisions
from app.services.workspace import (
    build_preview,
    decision_locked_field_groups,
    effective_tasks,
    locked_field_groups,
)


def _workspace(
    current_decisions=None,
    history_decisions=None,
    chat_records=None,
    quotes=None,
    evidence_keys=None,
    tasks=None,
):
    tasks = tasks or [
        {
            "编号": "W-01",
            "工作项": "账单导出",
            "责任人": "林川",
            "当前安排": "开发中",
            "截止日": "9 月 18 日",
            "验收条件": "未定",
        },
        {
            "编号": "W-02",
            "工作项": "邀请审批",
            "责任人": "周宁",
            "当前安排": "本期不做",
            "截止日": "未定",
            "验收条件": "未定",
        },
    ]
    for dec in history_decisions or []:
        dec.setdefault("origin", "history")
    for dec in current_decisions or []:
        dec.setdefault("origin", "current")
    return {
        "schema_version": 1,
        "workspace_id": "ws_abcdef12",
        "batch_seq": 1,
        "batch_id": "ws_abcdef12-b1",
        "revision": 5,
        "created_at": "2026-12-24T00:00:00+08:00",
        "updated_at": "2026-12-24T00:00:00+08:00",
        "task_table": {
            "filename": "t.csv",
            "columns": ["编号", "工作项", "责任人", "当前安排", "截止日", "验收条件"],
            "tasks": copy.deepcopy(tasks),
            "has_history": True,
        },
        "chat": {
            "filename": "c.csv",
            "records": copy.deepcopy(chat_records or []),
            "duplicate_count": 0,
            "raw_record_count": len(chat_records or []),
        },
        "history": {
            "decisions": copy.deepcopy(history_decisions or []),
            "items": [],
            "risks": [],
            "unchanged": [],
            "actions": [],
            "deferred_corrections": [],
            "regroup_records": [],
            "quotes": copy.deepcopy(quotes or {}),
            "seen": {},
        },
        "current": {
            "decisions": copy.deepcopy(current_decisions or []),
            "items": [],
            "risks": [],
            "unchanged": [],
            "actions": [],
            "action_suggestions": [],
            "deferred_corrections": [],
            "merges": [],
            "regroup_records": [],
            "analyzed_ids": [],
            "analysis": {"status": "completed", "calls": 1, "retries": 0, "duration_ms": 1},
            "analysis_attempted": True,
            "exported": None,
            "corrections": [],
            "evidence_keys": copy.deepcopy(evidence_keys or {}),
        },
        "metrics": {"analysis_runs": [], "batches": [], "effort": []},
        "warnings": [],
    }


def _pending(did, task_id, changes, evidence_ids, **extra):
    normalized_changes = []
    for field, before, proposed, *rest in changes:
        item = {
            "field": field,
            "before": before,
            "proposed": proposed,
            "after": before,
        }
        if rest:
            if rest[0] is not None:
                item["evidence_ids"] = list(rest[0])
        else:
            item["evidence_ids"] = list(evidence_ids)
        normalized_changes.append(item)
    out = {
        "id": did,
        "task_id": task_id,
        "state": "pending",
        "origin": "current",
        "summary": f"建议 {did}",
        "evidence_ids": list(evidence_ids),
        "changes": normalized_changes,
        "reason": f"AI 理由 {did}",
        "ai_reason": f"AI 理由 {did}",
    }
    out.update(extra)
    return out


def _deferred_reminder(did, task_id, evidence_ids, reason="等客服核查", resolved_by=None):
    out = {
        "id": did,
        "task_id": task_id,
        "state": "deferred",
        "origin": "history",
        "summary": f"旧提醒 {did}",
        "evidence_ids": list(evidence_ids),
        "changes": [
            {
                "field": "当前安排",
                "before": "开发中",
                "proposed": "待核查",
                "after": "开发中",
                "evidence_ids": list(evidence_ids),
            }
        ],
        "reason": reason,
        "ai_reason": reason,
    }
    if resolved_by:
        out["resolved_by"] = resolved_by
    return out


def _req(ws, ids, groups, reason="重新分组核对"):
    return RegroupRequest(
        workspace_id=ws["workspace_id"],
        revision=ws["revision"],
        decision_ids=ids,
        groups=[RegroupGroup(**g) for g in groups],
        reason=reason,
    )


def _assert_error(fn, code):
    with pytest.raises(AppError) as exc:
        fn()
    assert exc.value.code == code, exc.value
    return exc.value


def test_regroup_split_combined_decision_preserves_everything_and_locked_preview():
    reminder = _deferred_reminder("K0", "W-01", ["A-04"])
    src = _pending(
        "K1",
        "W-01",
        [
            ("责任人", "林川", "周宁", ["B-01"]),
            ("截止日", "9 月 18 日", "9 月 19 日", ["B-01"]),
            ("当前安排", "开发中", "全部导出开发完成，自测通过", ["B-05"]),
        ],
        ["B-01", "B-05"],
        summary="交接、改期与进展混在一起",
        reason="AI 理由：交接与进展",
        ai_reason="AI 理由：交接与进展",
        uncertain_points=["自测不等于验收"],
        related_decision_id="K0",
    )
    quotes = {"A-04": {"time": "9/15", "source": "项目负责人", "content": "W-01 先暂缓"}, "B-01": {"time": "9/16", "source": "项目负责人", "content": "W-01 周宁接手，改到 19 日"}}
    ws = _workspace([src], [reminder], quotes=quotes)
    assert decision_locked_field_groups(src) == [["责任人", "截止日"]]
    assert locked_field_groups(ws) == [["责任人", "截止日"]]
    preview_before = build_preview(ws)
    assert preview_before["locked_field_groups"] == [["责任人", "截止日"]]

    created, meta = decisions.regroup_decisions(
        ws,
        _req(
            ws,
            ["K1"],
            [
                {
                    "summary": "交接与改期",
                    "changes": [
                        {"field": "责任人", "evidence_ids": ["B-01"]},
                        {"field": "截止日", "evidence_ids": ["B-01"]},
                    ],
                    "related_decision_id": "K0",
                },
                {
                    "summary": "开发进展",
                    "changes": [{"field": "当前安排", "evidence_ids": ["B-05"]}],
                    "related_decision_id": None,
                },
            ],
            reason="交接和进展是两件独立事实",
        ),
    )
    assert meta["replaced_decision_ids"] == ["K1"]
    assert meta["decision_ids"] == ["K2", "K3"]  # 历史最高 K1，新编号不复用旧 K1
    assert [d["id"] for d in created] == ["K2", "K3"]
    current = ws["current"]["decisions"]
    assert [d["id"] for d in current] == ["K2", "K3"]  # 其他决定不含；旧 K1 已被替换
    first, second = created
    assert first["state"] == "pending" and second["state"] == "pending"
    assert first["summary"] == "交接与改期" and second["summary"] == "开发进展"
    assert [c["field"] for c in first["changes"]] == ["责任人", "截止日"]
    assert [c["field"] for c in second["changes"]] == ["当前安排"]
    assert all(c["after"] == c["before"] for d in created for c in d["changes"])
    assert first["regroup_from"] == ["K1"] and second["regroup_from"] == ["K1"]
    assert first["regroup_reason"] == "交接和进展是两件独立事实"
    assert first["adjustment_reason"] == "交接和进展是两件独立事实"
    assert first["ai_reason"] == "AI 理由：交接与进展"
    assert first["evidence_ids"] == ["B-01"]
    assert second["evidence_ids"] == ["B-05"]  # 不把无关组证据借给进展组
    assert first["related_decision_id"] == "K0" and "related_decision_id" not in second
    assert first["uncertain_points"] == ["自测不等于验收"]
    assert ws["history"]["decisions"][0]["resolved_by"] if ws["history"]["decisions"][0].get("resolved_by") else True
    assert "resolved_by" not in ws["history"]["decisions"][0]  # 合组本身不关闭旧提醒
    assert [d["编号"] for d in effective_tasks(ws)] == ["W-01", "W-02"]
    assert effective_tasks(ws)[0]["责任人"] == "林川"  # 合组不直接改表
    assert ws["current"]["exported"] is None
    assert ws["revision"] == 6
    assert ws["current"]["regroup_records"][0]["id"] == "RG1"
    assert ws["current"]["regroup_records"][0]["source_decisions"][0]["id"] == "K1"
    preview = build_preview(ws)
    assert preview["regroup_records"][0]["replaced_decision_ids"] == ["K1"]
    assert preview["regroup_records"][0]["decision_ids"] == ["K2", "K3"]
    assert preview["locked_field_groups"] == [["责任人", "截止日"]]
    assert "K1" not in [d["id"] for d in preview["decisions"]]
    _assert_error(lambda: decisions._find_decision(ws, "K1"), "DECISION_NOT_FOUND")

    # 分别确认：只有第一组的两格生效；旧提醒在确认时收起
    confirmed, _ = decisions.apply_decision(
        ws,
        DecisionRequest(workspace_id=ws["workspace_id"], revision=ws["revision"], decision_id="K2", action="confirm"),
    )
    task = effective_tasks(ws)[0]
    assert task["责任人"] == "周宁" and task["截止日"] == "9 月 19 日"
    assert task["当前安排"] == "开发中"
    assert ws["history"]["decisions"][0]["resolved_by"] == "K2"
    assert next(d for d in ws["current"]["decisions"] if d["id"] == "K3")["state"] == "pending"


def test_regroup_merge_multiple_decisions_and_validation_failures_are_atomic():
    reminder = _deferred_reminder("K0", "W-01", ["A-04"])
    k1 = _pending("K1", "W-01", [("责任人", "林川", "周宁", ["B-01"])], ["B-01"], related_decision_id="K0")
    k2 = _pending("K2", "W-01", [("截止日", "9 月 18 日", "9 月 19 日", ["B-01"])], ["B-01"])
    k3 = _pending("K3", "W-01", [("当前安排", "开发中", "开发完成，自测通过", ["B-05"])], ["B-05"])
    ws = _workspace([k1, k2, k3], [reminder])
    before = copy.deepcopy(ws)

    def rejected(groups, ids=None, reason="合并核对"):
        snap = copy.deepcopy(ws)
        err = _assert_error(lambda: decisions.regroup_decisions(ws, _req(ws, ids or ["K1", "K2"], groups, reason)), "INVALID_REGROUP")
        assert ws == snap, "校验失败必须不修改工作区"
        return err

    # 空组/遗漏/重复/新增字段/同字段冲突
    rejected([{"summary": "空", "changes": []}])
    rejected([{"summary": "只交接", "changes": [{"field": "责任人"}]}, {"summary": "空组", "changes": []}])
    rejected([{"summary": "交接", "changes": [{"field": "责任人"}]}])
    rejected(
        [
            {"summary": "交接", "changes": [{"field": "责任人"}]},
            {"summary": "重复", "changes": [{"field": "责任人"}]},
            {"summary": "截止", "changes": [{"field": "截止日"}]},
        ]
    )
    rejected(
        [
            {"summary": "交接", "changes": [{"field": "责任人"}, {"field": "截止日"}]},
            {"summary": "新增", "changes": [{"field": "验收条件"}]},
        ]
    )
    # 跨任务
    k_other = _pending("K9", "W-02", [("当前安排", "本期不做", "延期")], ["B-02"])
    ws_other = _workspace([k1, k_other], [reminder])
    snap = copy.deepcopy(ws_other)
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws_other,
            _req(ws_other, ["K1", "K9"], [{"summary": "合", "changes": [{"field": "责任人"}, {"field": "当前安排"}]}]),
        ),
        "INVALID_REGROUP",
    )
    assert ws_other == snap
    # 同一字段冲突（两条决定都改当前安排）
    k_dup = _pending("K8", "W-01", [("当前安排", "开发中", "另一个建议", ["B-05"])], ["B-05"])
    ws_dup = _workspace([k3, k_dup], [])
    snap = copy.deepcopy(ws_dup)
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws_dup,
            _req(ws_dup, ["K3", "K8"], [{"summary": "同字段", "changes": [{"field": "当前安排"}]}]),
        ),
        "INVALID_REGROUP",
    )
    assert ws_dup == snap
    # 非待处理/历史决定
    confirmed = _pending("K4", "W-01", [("当前安排", "开发中", "已确认", ["B-05"])], ["B-05"])
    confirmed["state"] = "confirmed"
    ws_conf = _workspace([confirmed], [])
    snap = copy.deepcopy(ws_conf)
    _assert_error(
        lambda: decisions.regroup_decisions(ws_conf, _req(ws_conf, ["K4"], [{"summary": "x", "changes": [{"field": "当前安排"}]}])),
        "INVALID_DECISION_STATE",
    )
    assert ws_conf == snap
    ws_hist = _workspace([], [reminder])
    snap = copy.deepcopy(ws_hist)
    _assert_error(
        lambda: decisions.regroup_decisions(ws_hist, _req(ws_hist, ["K0"], [{"summary": "x", "changes": [{"field": "当前安排"}]}])),
        "HISTORY_DECISION_IMMUTABLE",
    )
    assert ws_hist == snap
    # 旧提醒承接：缺失、重复、非源关联、被外部待处理占用
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws,
            _req(
                ws,
                ["K1", "K2"],
                [{"summary": "交接", "changes": [{"field": "责任人"}, {"field": "截止日"}]}],
            ),
        ),
        "REGROUP_REMINDER_REQUIRED",
    )
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws,
            _req(
                ws,
                ["K1", "K2"],
                [
                    {"summary": "a", "changes": [{"field": "责任人"}], "related_decision_id": "K0"},
                    {"summary": "b", "changes": [{"field": "截止日"}], "related_decision_id": "K0"},
                ],
            ),
        ),
        "REGROUP_REMINDER_REQUIRED",
    )
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws,
            _req(
                ws,
                ["K1", "K2"],
                [
                    {"summary": "a", "changes": [{"field": "责任人"}], "related_decision_id": "K0"},
                    {"summary": "b", "changes": [{"field": "截止日"}], "related_decision_id": "K99"},
                ],
            ),
        ),
        "INVALID_REGROUP",
    )
    occupied = _pending("K5", "W-01", [("当前安排", "开发中", "外部占用", ["B-05"])], ["B-05"], related_decision_id="K0")
    ws_occ = _workspace([k1, k2, occupied], [reminder])
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws_occ,
            _req(
                ws_occ,
                ["K1", "K2"],
                [{"summary": "交", "changes": [{"field": "责任人"}, {"field": "截止日"}], "related_decision_id": "K0"}],
            ),
        ),
        "REMINDER_ALREADY_LINKED",
    )
    # 原工作区没有被上述失败修改
    assert ws == before

    # 合法合并 K1+K2（交接绑定）与 K3 分开；旧提醒由交接组承接
    created, meta = decisions.regroup_decisions(
        ws,
        _req(
            ws,
            ["K1", "K2", "K3"],
            [
                {
                    "summary": "交接与改期",
                    "changes": [{"field": "责任人"}, {"field": "截止日"}],
                    "related_decision_id": "K0",
                },
                {
                    "summary": "开发进展",
                    "changes": [{"field": "当前安排"}],
                },
            ],
            reason="同一次交接合并，进展保持单独",
        ),
    )
    assert meta["decision_ids"] == ["K4", "K5"]
    assert len(created) == 2
    merged, progress = created
    assert merged["summary"] == "交接与改期"
    assert [c["field"] for c in merged["changes"]] == ["责任人", "截止日"]
    assert merged["regroup_from"] == ["K1", "K2"]
    assert merged["evidence_ids"] == ["B-01"]
    assert merged["related_decision_id"] == "K0"
    assert merged["ai_reason"] == "AI 理由 K1；AI 理由 K2"
    assert progress["regroup_from"] == ["K3"]
    assert progress["evidence_ids"] == ["B-05"]
    assert [d["id"] for d in ws["current"]["decisions"]] == ["K4", "K5"]
    assert effective_tasks(ws)[0]["责任人"] == "林川"
    assert ws["revision"] == 6


def test_regroup_bound_fields_rejected_and_evidence_not_borrowed():
    src = _pending(
        "K1",
        "W-01",
        [
            ("责任人", "林川", "周宁", ["B-01"]),
            ("截止日", "9 月 18 日", "9 月 19 日", ["B-01"]),
            ("当前安排", "开发中", "开发完成", ["B-05"]),
        ],
        ["B-01", "B-05"],
    )
    ws = _workspace([src], [])
    snap = copy.deepcopy(ws)
    err = _assert_error(
        lambda: decisions.regroup_decisions(
            ws,
            _req(
                ws,
                ["K1"],
                [
                    {"summary": "交接", "changes": [{"field": "责任人"}]},
                    {"summary": "改期", "changes": [{"field": "截止日"}]},
                    {"summary": "进展", "changes": [{"field": "当前安排"}]},
                ],
            ),
        ),
        "INVALID_REGROUP",
    )
    assert "绑定字段" in err.message
    assert ws == snap

    # 不相关字段的验收证据不能借给另一组
    criteria = _pending(
        "K2",
        "W-01",
        [
            ("当前安排", "开发中", "待验收", ["B-05"]),
            ("验收条件", "未定", "已验收", ["E-02"]),
        ],
        ["B-05", "E-02"],
        acceptance_claim=True,
        requires_acceptance_confirmation=True,
    )
    ws2 = _workspace([criteria], [])
    snap2 = copy.deepcopy(ws2)
    err = _assert_error(
        lambda: decisions.regroup_decisions(
            ws2,
            _req(
                ws2,
                ["K2"],
                [
                    {"summary": "进展", "changes": [{"field": "当前安排", "evidence_ids": ["B-05", "E-02"]}]},
                    {"summary": "验收条件", "changes": [{"field": "验收条件", "evidence_ids": ["E-02"]}]},
                ],
            ),
        ),
        "INVALID_REGROUP",
    )
    assert "不得借用" in err.message or "不属于" in err.message
    assert ws2 == snap2
    # 原字段依据不足时，可从源决定已有依据中指定；但不得借另一条决定的证据
    no_field_ev = _pending(
        "K3",
        "W-01",
        [("当前安排", "开发中", "待确认", None)],
        ["B-05", "A-01"],
    )
    ws3 = _workspace([no_field_ev], [])
    _assert_error(
        lambda: decisions.regroup_decisions(
            ws3,
            _req(ws3, ["K3"], [{"summary": "进展", "changes": [{"field": "当前安排"}]}]),
        ),
        "INVALID_REGROUP",
    )
    err = _assert_error(
        lambda: decisions.regroup_decisions(
            ws3,
            _req(ws3, ["K3"], [{"summary": "进展", "changes": [{"field": "当前安排", "evidence_ids": ["B-05", "X-99"]}]}]),
        ),
        "INVALID_REGROUP",
    )
    created, _ = decisions.regroup_decisions(
        ws3,
        _req(ws3, ["K3"], [{"summary": "进展", "changes": [{"field": "当前安排", "evidence_ids": ["B-05"]}]}]),
    )
    assert created[0]["evidence_ids"] == ["B-05"]
    assert created[0]["changes"][0]["evidence_ids"] == ["B-05"]

    # 合法拆开时：两个新组的验收标记按字段重新计算，验收证据只留在验收条件组
    created2, _ = decisions.regroup_decisions(
        ws2,
        _req(
            ws2,
            ["K2"],
            [
                {"summary": "进展", "changes": [{"field": "当前安排", "evidence_ids": ["B-05"]}]},
                {"summary": "验收条件", "changes": [{"field": "验收条件", "evidence_ids": ["E-02"]}]},
            ],
        ),
    )
    progress, criteria_dec = created2
    assert not progress.get("acceptance_claim")
    assert progress["evidence_ids"] == ["B-05"]
    assert criteria_dec["evidence_ids"] == ["E-02"]
    assert criteria_dec["acceptance_claim"] is True


def test_relationship_reassign_unlink_validation_and_evidence_pruning():
    reminders = [
        _deferred_reminder("K0", "W-01", ["A-01"]),
        _deferred_reminder("K1", "W-01", ["B-01"]),
        _deferred_reminder("K2", "W-01", ["C-01"]),
        _deferred_reminder("K3", "W-02", ["D-01"]),
        _deferred_reminder("K4", "W-01", ["E-01"], resolved_by="K9"),
    ]
    pending = _pending(
        "K5",
        "W-01",
        [("当前安排", "开发中", "已验收", ["M-1", "A-01"])],
        ["M-1", "A-01"],
        acceptance_claim=True,
        requires_acceptance_confirmation=True,
        related_decision_id="K0",
    )
    occupied = _pending("K6", "W-01", [("责任人", "林川", "周宁", ["M-1"])], ["M-1"], related_decision_id="K1")
    quotes = {
        "A-01": {"time": "9/16", "source": "项目负责人", "content": "W-01 已验收"},
        "B-01": {"time": "9/16", "source": "项目负责人", "content": "W-01 旧提醒 B"},
        "C-01": {"time": "9/16", "source": "项目负责人", "content": "W-01 旧提醒 C"},
        "D-01": {"time": "9/16", "source": "项目负责人", "content": "W-02 旧提醒"},
        "E-01": {"time": "9/16", "source": "客服", "content": "W-01 已收起提醒"},
    }
    chat = [{"编号": "M-1", "时间": "9/17", "来源": "开发", "内容": "W-01 待更新"}]
    ws = _workspace([pending, occupied], reminders, chat_records=chat, quotes=quotes)
    before = copy.deepcopy(ws)

    def rel(target, reason="改挂测试"):
        return decisions.relationship(
            ws,
            RelationshipRequest(
                workspace_id=ws["workspace_id"],
                revision=ws["revision"],
                decision_id="K5",
                related_decision_id=target,
                reason=reason,
            ),
        )

    def fail(target, code):
        snap = copy.deepcopy(ws)
        err = _assert_error(lambda: rel(target), code)
        assert ws == snap, "失败时原关联和全部状态必须保持不变"
        return err

    fail("K5", "INVALID_RELATIONSHIP")  # 自关联
    fail("K99", "REMINDER_NOT_FOUND")
    fail("K3", "INVALID_RELATED_REMINDER")  # 跨任务
    fail("K4", "REMINDER_ALREADY_RESOLVED")
    fail("K1", "REMINDER_ALREADY_LINKED")  # 被 K6 占用
    # 当前批次决定/历史非暂缓不能作为目标
    fail("K6", "INVALID_RELATED_REMINDER")
    confirmed_history = copy.deepcopy(reminders[0])
    confirmed_history["id"] = "K7"
    confirmed_history["state"] = "confirmed"
    ws_hist_target = copy.deepcopy(ws)
    ws_hist_target["history"]["decisions"].append(confirmed_history)
    err = _assert_error(
        lambda: decisions.relationship(
            ws_hist_target,
            RelationshipRequest(
                workspace_id=ws_hist_target["workspace_id"],
                revision=ws_hist_target["revision"],
                decision_id="K5",
                related_decision_id="K7",
                reason="无效目标",
            ),
        ),
        "INVALID_RELATED_REMINDER",
    )
    assert ws_hist_target["current"]["decisions"][0]["related_decision_id"] == "K0"
    # 已处理决定不能改关系；历史决定只读
    ws_nonpending = copy.deepcopy(ws)
    ws_nonpending["current"]["decisions"][0]["state"] = "confirmed"
    _assert_error(
        lambda: decisions.relationship(
            ws_nonpending,
            RelationshipRequest(
                workspace_id=ws_nonpending["workspace_id"],
                revision=ws_nonpending["revision"],
                decision_id="K5",
                related_decision_id="K2",
                reason="已确认",
            ),
        ),
        "INVALID_DECISION_STATE",
    )
    _assert_error(
        lambda: decisions.relationship(
            ws,
            RelationshipRequest(
                workspace_id=ws["workspace_id"],
                revision=ws["revision"],
                decision_id="K0",
                related_decision_id="K2",
                reason="历史只读",
            ),
        ),
        "HISTORY_DECISION_IMMUTABLE",
    )
    # 已无关联时解除：旧接口兼容错误
    ws_no_link = copy.deepcopy(ws)
    ws_no_link["current"]["decisions"][0].pop("related_decision_id")
    _assert_error(
        lambda: decisions.relationship(
            ws_no_link,
            RelationshipRequest(
                workspace_id=ws_no_link["workspace_id"],
                revision=ws_no_link["revision"],
                decision_id="K5",
                related_decision_id=None,
                reason="解除",
            ),
        ),
        "NO_LINKED_REMINDER",
    )
    assert ws == before

    # 成功改挂到 K2：旧提醒 K0 仍保留，不关闭任何提醒；旧提醒独有的 A-01 从新建议依据中移除
    changed = rel("K2", "两条不是同一件事")
    assert changed is ws["current"]["decisions"][0]
    assert changed["related_decision_id"] == "K2"
    assert "unlinked_reminder_id" not in changed
    assert changed["evidence_ids"] == ["M-1"]
    assert changed["changes"][0]["evidence_ids"] == ["M-1"]
    assert changed["relationship_history"][-1]["action"] == "reassign"
    assert changed["relationship_history"][-1]["from_related_decision_id"] == "K0"
    assert changed["relationship_history"][-1]["to_related_decision_id"] == "K2"
    assert changed["relationship_history"][-1]["reason"] == "两条不是同一件事"
    assert changed["relationship_history"][-1]["removed_evidence_ids"] == ["A-01"]
    by_id = {d["id"]: d for d in ws["history"]["decisions"]}
    assert by_id["K0"]["state"] == "deferred" and "resolved_by" not in by_id["K0"]
    assert by_id["K2"]["state"] == "deferred" and "resolved_by" not in by_id["K2"]
    assert ws["current"]["decisions"][1]["related_decision_id"] == "K1"
    assert effective_tasks(ws)[0]["当前安排"] == "开发中"
    assert ws["revision"] == 6
    assert ws["current"]["exported"] is None

    # 解除后不能继续用旧提醒独有的负责人验收原话写入
    err = _assert_error(
        lambda: decisions.apply_decision(
            ws,
            DecisionRequest(
                workspace_id=ws["workspace_id"],
                revision=ws["revision"],
                decision_id="K5",
                action="confirm",
                confirm_acceptance=True,
            ),
        ),
        "ACCEPTANCE_EVIDENCE_MISSING",
    )
    assert "W-01" in err.message

    # 再解除 K2：保留 K2 提醒，unlinked 记录与人类纠正历史保留
    changed = rel(None, "确认不是同一件事")
    assert "related_decision_id" not in changed
    assert changed["unlinked_reminder_id"] == "K2"
    assert changed["unlinked_reason"] == "确认不是同一件事"
    assert changed["relationship_history"][-1]["action"] == "unlink"
    assert changed["relationship_history"][-1]["to_related_decision_id"] is None
    assert by_id["K2"]["state"] == "deferred" and "resolved_by" not in by_id["K2"]
    assert ws["revision"] == 7

    # 旧接口 /unlink-reminder 仍兼容（service 层同逻辑、保留响应字段）
    from app.schemas.api import UnlinkReminderRequest

    ws_legacy = _workspace(
        [_pending("K10", "W-01", [("当前安排", "开发中", "待更新", ["M-1"])], ["M-1"], related_decision_id="K0")],
        [_deferred_reminder("K0", "W-01", ["A-01"])],
        chat_records=chat,
    )
    legacy_decision = decisions.unlink_reminder(
        ws_legacy,
        "K10",
        UnlinkReminderRequest(
            workspace_id=ws_legacy["workspace_id"],
            revision=ws_legacy["revision"],
            reason="旧接口测试",
        ),
    )
    assert "related_decision_id" not in legacy_decision
    assert legacy_decision["unlinked_reminder_id"] == "K0"
    assert legacy_decision["relationship_history"][-1]["action"] == "unlink"


def test_regroup_relationship_api_persistence_restart_export_reload(app_factory):
    import csv
    import io
    import json as jsonlib

    from app.main import create_app
    from tests.authorized import owner_client
    from tests.conftest import FakeModelClient

    reminder_a = _deferred_reminder("H0", "W-01", ["A-01"])
    reminder_b = _deferred_reminder("H1", "W-01", ["B-02"])
    reminder_other = _deferred_reminder("H8", "W-02", ["C-03"])
    resolved = _deferred_reminder("H9", "W-01", ["D-04"], resolved_by="H99")
    source = _pending(
        "K2",
        "W-01",
        [
            ("责任人", "林川", "周宁", ["M-1", "A-01"]),
            ("截止日", "9 月 18 日", "9 月 19 日", ["M-1", "A-01"]),
            ("当前安排", "开发中", "开发完成，自测通过", ["M-1", "A-01"]),
        ],
        ["M-1", "A-01"],
        summary="交接、改期与进展",
        reason="AI 判断",
        ai_reason="AI 判断",
        related_decision_id="H0",
    )
    quotes = {
        "A-01": {"time": "9/16", "source": "项目负责人", "content": "W-01 旧提醒 A"},
        "B-02": {"time": "9/16", "source": "项目负责人", "content": "W-01 旧提醒 B"},
        "C-03": {"time": "9/16", "source": "项目负责人", "content": "W-02 旧提醒"},
        "D-04": {"time": "9/16", "source": "客服", "content": "W-01 已收起"},
    }
    chat = [{"编号": "M-1", "时间": "9/17", "来源": "项目负责人", "内容": "W-01 继续按新安排推进"}]
    ws = _workspace([source], [reminder_a, reminder_b, reminder_other, resolved], chat_records=chat, quotes=quotes, evidence_keys={"M-1": "M-1"})
    ws["current"]["analyzed_ids"] = ["M-1"]
    client, _ = app_factory([])
    store = client.app.state.store
    store.save(ws)

    r = client.get("/api/workspaces/ws_abcdef12")
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["revision"] == 5
    assert preview["locked_field_groups"] == [["责任人", "截止日"]]
    assert preview["current"] if "current" in preview else True

    # 修订冲突：旧修订不生效
    r = client.post(
        "/api/decisions/regroup",
        json={
            "workspace_id": "ws_abcdef12",
            "revision": 4,
            "decision_ids": ["K2"],
            "groups": [{"summary": "x", "changes": [{"field": "责任人"}]}],
        },
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "REVISION_CONFLICT"

    # 重新合组：拆开混合建议，交接组承接旧提醒 H0
    r = client.post(
        "/api/decisions/regroup",
        json={
            "workspace_id": "ws_abcdef12",
            "revision": 5,
            "decision_ids": ["K2"],
            "reason": "交接和进展分开核对",
            "groups": [
                {
                    "summary": "交接与改期",
                    "changes": [{"field": "责任人"}, {"field": "截止日"}],
                    "related_decision_id": "H0",
                },
                {"summary": "开发进展", "changes": [{"field": "当前安排"}], "related_decision_id": None},
            ],
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert set(out["replaced_decision_ids"]) == {"K2"}
    assert out["decision_ids"] == ["K3", "K4"]
    assert out["revision"] == 6
    assert out["batch_id"] == "ws_abcdef12-b1"
    # 响应 preview 完整且与持久化重读一致
    reloaded = client.get("/api/workspaces/ws_abcdef12").json()
    assert reloaded["revision"] == 6
    assert [d["id"] for d in reloaded["decisions"] if d["origin"] == "current"] == ["K3", "K4"]
    k3 = next(d for d in reloaded["decisions"] if d["id"] == "K3")
    k4 = next(d for d in reloaded["decisions"] if d["id"] == "K4")
    assert k3["regroup_from"] == ["K2"] and k3["regroup_reason"] == "交接和进展分开核对"
    assert k3["related_decision_id"] == "H0"
    assert k3["evidence_ids"] == ["M-1", "A-01"]
    assert k4["regroup_from"] == ["K2"] and "related_decision_id" not in k4
    assert reloaded["regroup_records"][0]["id"] == "RG1"
    assert reloaded["regroup_records"][0]["replaced_decision_ids"] == ["K2"]
    assert reloaded["regroup_records"][0]["decision_ids"] == ["K3", "K4"]
    assert next(d for d in reloaded["history"]["deferred"] if d["id"] == "H0").get("resolved_by") is None
    assert next(d for d in reloaded["tasks"] if d["编号"] == "W-01")["责任人"] == "林川"
    assert store.load("ws_abcdef12")["current"]["regroup_records"][0]["decision_ids"] == ["K3", "K4"]

    # relationship：显式字段缺失 → 400；带旧修订 → 409
    r = client.post(
        "/api/decisions/relationship",
        json={"workspace_id": "ws_abcdef12", "revision": 6, "decision_id": "K3", "reason": "缺少字段"},
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = client.post(
        "/api/decisions/relationship",
        json={"workspace_id": "ws_abcdef12", "revision": 5, "decision_id": "K3", "related_decision_id": None},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "REVISION_CONFLICT"

    # 建立 K4→H1；K3→H1 因已被 K4 占用失败且 K3 仍在 H0；跨任务/已解决/自关联失败
    r = client.post(
        "/api/decisions/relationship",
        json={
            "workspace_id": "ws_abcdef12",
            "revision": 6,
            "decision_id": "K4",
            "related_decision_id": "H1",
            "reason": "K4 对应旧提醒 B",
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    assert rev == 7
    assert out["decision"]["id"] == "K4" and out["decision"]["related_decision_id"] == "H1"
    assert out["decision"]["relationship_history"][-1]["action"] == "link"
    assert out["preview"]["history"]["deferred"]
    r = client.post(
        "/api/decisions/relationship",
        json={
            "workspace_id": "ws_abcdef12",
            "revision": rev,
            "decision_id": "K3",
            "related_decision_id": "H1",
            "reason": "尝试改挂被占用的提醒",
        },
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "REMINDER_ALREADY_LINKED"
    state = client.get("/api/workspaces/ws_abcdef12").json()
    assert state["revision"] == rev
    assert next(d for d in state["decisions"] if d["id"] == "K3")["related_decision_id"] == "H0"
    for target, status, code in [("H8", 400, "INVALID_RELATED_REMINDER"), ("H9", 409, "REMINDER_ALREADY_RESOLVED"), ("K3", 400, "INVALID_RELATIONSHIP")]:
        r = client.post(
            "/api/decisions/relationship",
            json={
                "workspace_id": "ws_abcdef12",
                "revision": rev,
                "decision_id": "K3",
                "related_decision_id": target,
                "reason": "错误目标",
            },
        )
        assert r.status_code == status and r.json()["error"]["code"] == code, (target, r.text)
    state = client.get("/api/workspaces/ws_abcdef12").json()
    assert state["revision"] == rev

    # 解除 H0：旧提醒保留；旧提醒独有的 A-01 被剪掉；决定仍是待处理且 ID 不变
    r = client.post(
        "/api/decisions/relationship",
        json={
            "workspace_id": "ws_abcdef12",
            "revision": rev,
            "decision_id": "K3",
            "related_decision_id": None,
            "reason": "K3 和旧提醒 A 不是同一件事",
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    rev = out["revision"]
    k3 = out["decision"]
    assert "related_decision_id" not in k3
    assert k3["unlinked_reminder_id"] == "H0"
    assert k3["unlinked_reason"] == "K3 和旧提醒 A 不是同一件事"
    assert k3["evidence_ids"] == ["M-1"]
    assert k3["changes"][0]["evidence_ids"] == ["M-1"]
    assert k3["relationship_history"][-1]["action"] == "unlink"
    assert k3["relationship_history"][-1]["removed_evidence_ids"] == ["A-01"]
    assert out["preview"]["revision"] == rev
    deferred_after_unlink = {d["id"]: d for d in out["preview"]["history"]["deferred"]}
    assert "H0" in deferred_after_unlink and deferred_after_unlink["H0"].get("resolved_by") is None
    assert "H1" in deferred_after_unlink and deferred_after_unlink["H1"].get("resolved_by") is None
    assert next(t for t in out["preview"]["tasks"] if t["编号"] == "W-01")["责任人"] == "林川"

    # 重启（用同一数据目录新建应用）后状态与人工纠正记录仍可读
    restarted = owner_client(create_app(settings=client.app.state.settings, model_client=FakeModelClient([])))
    after_restart = restarted.get("/api/workspaces/ws_abcdef12").json()
    assert after_restart["revision"] == rev
    k3_after = next(d for d in after_restart["decisions"] if d["id"] == "K3")
    assert "related_decision_id" not in k3_after
    assert k3_after["evidence_ids"] == ["M-1"]
    assert k3_after["relationship_history"] == k3["relationship_history"]
    assert after_restart["regroup_records"][0]["decision_ids"] == ["K3", "K4"]
    assert after_restart["locked_field_groups"] == [["责任人", "截止日"]]

    # 确认 K3（交接两格一起生效），否决 K4（保留与 H1 的关联记录但不关 H1）
    r = restarted.post(
        "/api/decisions",
        json={"workspace_id": "ws_abcdef12", "revision": rev, "decision_id": "K3", "action": "confirm"},
    )
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    task = next(t for t in r.json()["preview"]["tasks"] if t["编号"] == "W-01")
    assert task["责任人"] == "周宁" and task["截止日"] == "9 月 19 日"
    assert task["当前安排"] == "开发中"
    k0_after_confirm = next(d for d in r.json()["preview"]["history"]["deferred"] if d["id"] == "H0")
    assert k0_after_confirm.get("resolved_by") is None
    assert "H0" in [d["id"] for d in r.json()["preview"]["history"]["deferred"]]
    r = restarted.post(
        "/api/decisions",
        json={
            "workspace_id": "ws_abcdef12",
            "revision": rev,
            "decision_id": "K4",
            "action": "reject",
            "reason": "进展后续另批核对",
        },
    )
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    # 真实导出：七列表第七列保留来源映射、人工理由与关系纠正记录；继续后可单文件重载
    r = restarted.post("/api/export", json={"workspace_id": "ws_abcdef12", "revision": rev})
    assert r.status_code == 200, r.text
    exp = r.json()
    csv_text = exp["files"]["task_table"]["content"]
    rows = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff"))))
    sheet = next(o["sheet"] for o in (jsonlib.loads(row[6]) for row in rows[1:]) if "sheet" in o)
    assert sheet["regroup_records"][0]["replaced_decision_ids"] == ["K2"]
    assert sheet["regroup_records"][0]["decision_ids"] == ["K3", "K4"]
    assert sheet["regroup_records"][0]["groups"][0]["fields"] == ["责任人", "截止日"]
    serialized_decisions = []
    for row in rows[1:]:
        obj = jsonlib.loads(row[6])
        serialized_decisions.extend(obj.get("decisions", []))
    k3_sheet = next(d for d in serialized_decisions if d["id"] == "K3")
    k4_sheet = next(d for d in serialized_decisions if d["id"] == "K4")
    assert k3_sheet["regroup_from"] == ["K2"]
    assert k3_sheet["regroup_reason"] == "交接和进展分开核对"
    assert k4_sheet["relationship_history"][-1]["action"] == "link"
    assert k4_sheet["relationship_history"][-1]["to_related_decision_id"] == "H1"
    assert exp["revision"] == 11  # 5→6 regroup→7 relationship→8 unlink→9 confirm→10 reject→11 export
    r = restarted.post("/api/continue", json={"workspace_id": "ws_abcdef12", "revision": exp["revision"]})
    assert r.status_code == 200, r.text
    # 新工作区只上传七列 CSV：仍可追溯来源、人工理由、关系历史与两个活动旧提醒
    handoff_client, _ = app_factory([])
    r = handoff_client.post(
        "/api/import",
        files={"task_table": ("exported.csv", csv_text.encode("utf-8-sig"), "text/csv")},
    )
    assert r.status_code == 200, r.text
    handoff = r.json()
    handoff_k3 = next(d for d in handoff["decisions"] if d["id"] == "K3")
    handoff_k4 = next(d for d in handoff["decisions"] if d["id"] == "K4")
    assert handoff_k3["origin"] == "history" and handoff_k3["state"] == "confirmed"
    assert handoff_k3["regroup_from"] == ["K2"]
    assert handoff_k3["regroup_reason"] == "交接和进展分开核对"
    assert handoff_k4["relationship_history"][-1]["action"] == "link"
    assert handoff["history"]["regroup_records"][0]["replaced_decision_ids"] == ["K2"]
    assert handoff["history"]["regroup_records"][0]["decision_ids"] == ["K3", "K4"]
    assert {d["id"] for d in handoff["history"]["deferred"]} == {"H0", "H1", "H8"}
    assert all(d.get("resolved_by") is None for d in handoff["history"]["deferred"])
    assert next(t for t in handoff["tasks"] if t["编号"] == "W-01")["责任人"] == "周宁"
    assert next(t for t in handoff["tasks"] if t["编号"] == "W-01")["截止日"] == "9 月 19 日"

    # 旧接口 /unlink-reminder 仍可用且与 relationship 逻辑一致
    r = client.post("/api/decisions/K4/unlink-reminder", json={"workspace_id": "ws_abcdef12", "revision": 5})
    assert r.status_code == 409  # 旧修订
