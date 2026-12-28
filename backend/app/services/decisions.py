from __future__ import annotations

import copy

from app.core.audit import now_iso
from app.core.errors import AppError
from app.schemas.api import (
    DecisionRequest,
    RegroupRequest,
    RelationshipRequest,
    SplitDecisionRequest,
    UndoMergeRequest,
    UnlinkReminderRequest,
)
from app.services import permissions
from app.services.workspace import (
    all_decisions,
    decision_locked_field_groups,
    is_active_deferred,
    next_number,
)


def _find_decision(workspace: dict, decision_id: str) -> dict:
    for dec in workspace["current"]["decisions"]:
        if dec.get("id") == decision_id:
            return dec
    for dec in workspace["history"]["decisions"]:
        if dec.get("id") == decision_id:
            raise AppError(
                "HISTORY_DECISION_IMMUTABLE",
                f"决定 {decision_id} 来自上一批已保存的记录，只读，不能在本批修改或撤销；"
                "如需重新处理，请在后续批次用新依据重新核对。",
                409,
            )
    raise AppError("DECISION_NOT_FOUND", f"找不到决定 {decision_id}。", 404)


def _task_label(workspace: dict, task_id: str) -> str:
    for task in workspace.get("task_table", {}).get("tasks", []):
        if task.get("编号") == task_id:
            return f"{task_id} {task.get('工作项', '')}".strip()
    return task_id


def _evidence_map(workspace: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for qid, quote in workspace.get("history", {}).get("quotes", {}).items():
        result[qid] = {
            "编号": qid,
            "时间": quote.get("time", ""),
            "来源": quote.get("source", ""),
            "内容": quote.get("content", ""),
        }
    evidence_keys = workspace.get("current", {}).get("evidence_keys", {}) or {}
    for rec in (workspace.get("chat") or {}).get("records", []):
        mid = rec.get("编号", "")
        key = evidence_keys.get(mid, mid)
        result.setdefault(key, rec)
    return result


def _has_acceptance_evidence(workspace: dict, decision: dict, task: dict | None, fields: list[str]) -> bool:
    evidence_map = _evidence_map(workspace)
    tasks = workspace["task_table"]["tasks"]
    groups = [permissions.field_evidence(decision, field) for field in fields]
    return bool(task) and all(
        any(permissions.is_acceptance_evidence(evidence_map.get(eid), task, tasks) for eid in ids)
        for ids in (groups or [decision.get("evidence_ids", [])])
    )


def _has_acceptance_criteria_approval(workspace: dict, decision: dict, task: dict | None) -> bool:
    evidence_map = _evidence_map(workspace)
    tasks = workspace["task_table"]["tasks"]
    return bool(task) and any(
        permissions.is_acceptance_criteria_approval(evidence_map.get(eid), task, tasks)
        for eid in permissions.field_evidence(decision, "验收条件")
    )


def _criteria_approval_error(workspace: dict, decision: dict, verb: str) -> AppError:
    label = _task_label(workspace, decision.get("task_id", ""))
    return AppError(
        "ACCEPTANCE_CRITERIA_APPROVAL_MISSING",
        f"任务「{label}」{verb}要修改「验收条件」，必须引用同一任务「项目负责人」明确批准或变更验收条件的原话；"
        "客户材料的销售/客服转述、收到材料、对其他任务的批准、同号未批准旧版、疑问、计划或否定都不能作为依据。"
        "本次未修改任务表，已确认的其他决定与草稿保留；请保留验收条件原值，把客户细则放入待核实/跟进动作，或补充负责人明确批准原话后再处理。",
        400,
    )


def _task_for(workspace: dict, task_id: str) -> dict | None:
    for task in workspace.get("task_table", {}).get("tasks", []):
        if task.get("编号") == task_id:
            return task
    return None


def _check_field_conflict(workspace: dict, decision: dict, target_fields: list[str]) -> None:
    for other in workspace["current"]["decisions"]:
        if other is decision or other.get("state") not in ("confirmed", "modified"):
            continue
        if other.get("task_id") != decision.get("task_id"):
            continue
        for change in other.get("changes", []):
            if change.get("field") in target_fields:
                raise AppError(
                    "FIELD_CONFLICT",
                    f"字段「{_task_label(workspace, decision.get('task_id', ''))} · {change.get('field')}」"
                    f"已经被决定 {other.get('id')} 修改。已生效的改动仍保留在任务表里，本次提交未生效；"
                    "请先撤销或核对冲突后，再继续处理这条建议。",
                    409,
                )


def _require_reason(req: DecisionRequest, action_label: str) -> str:
    reason = (req.reason or "").strip()
    if not reason:
        raise AppError("REASON_REQUIRED", f"{action_label}必须填写理由，程序不会代你选择或填写。", 400)
    return reason


def _find_related_reminder(workspace: dict, decision: dict) -> dict | None:
    related_id = decision.get("related_decision_id")
    if not related_id:
        return None
    for old in workspace.get("history", {}).get("decisions", []) + workspace.get("current", {}).get("decisions", []):
        if old.get("id") == related_id:
            if not is_active_deferred(old):
                raise AppError(
                    "REMINDER_ALREADY_RESOLVED",
                    f"关联的旧提醒 {related_id} 已经收起或不再是暂缓状态，不能再用它合并。"
                    "已确认的决定和其他提醒保持不变，请刷新后按当前状态继续核对。",
                    409,
                )
            if old.get("task_id") != decision.get("task_id"):
                raise AppError(
                    "INVALID_RELATED_REMINDER",
                    f"关联的旧提醒 {related_id} 属于任务 {old.get('task_id')}，不能跨任务合并。"
                    "当前建议尚未保存，旧提醒仍保留。",
                    400,
                )
            return old
    raise AppError(
        "REMINDER_NOT_FOUND",
        f"找不到关联的旧提醒 {related_id}。当前建议尚未保存，请刷新后重新核对或选择「不是同一件事」。",
        404,
    )


def _resolve_old_reminder(old: dict | None, new_decision: dict) -> None:
    if old is None:
        return
    old["resolved_by"] = new_decision["id"]
    ids = list(new_decision.get("resolved_reminders", []))
    if old["id"] not in ids:
        ids.append(old["id"])
    new_decision["resolved_reminders"] = ids


def _derive_final_summary(decision: dict, new_values: dict[str, str], reason: str) -> str:
    parts: list[str] = []
    for change in decision.get("changes", []):
        field = change.get("field", "")
        after = new_values.get(field, change.get("after", ""))
        before = change.get("before", "")
        if after != before:
            parts.append(f"{field}改为「{after}」")
    if parts:
        return "；".join(parts)
    return reason


def _acceptance_error(workspace: dict, decision: dict, verb: str) -> AppError:
    label = _task_label(workspace, decision.get("task_id", ""))
    return AppError(
        "ACCEPTANCE_EVIDENCE_MISSING",
        f"任务「{label}」{verb}涉及写入「已验收」类结论，必须引用同一任务的项目负责人明确验收原话；"
        "疑问、计划、附条件表态、否定、自测或客服核查结果都不能作为验收依据。"
        "本次未修改任务表，已确认的其他决定保留；请补充负责人原话依据，或把结果改写为「尚未验收通过」等客观进展后再保存。",
        400,
    )


def apply_decision(workspace: dict, req: DecisionRequest) -> tuple[dict, dict]:
    """返回 (受影响的最新决定, 附加信息)；继续暂缓合并时决定为更新后的旧提醒。"""
    decision = _find_decision(workspace, req.decision_id)
    state = decision.get("state")
    meta: dict = {}

    if req.action == "undo":
        if state == "pending":
            raise AppError("INVALID_DECISION_STATE", f"决定 {req.decision_id} 当前已经是待处理状态，无需撤销。", 400)
        if state not in ("confirmed", "modified", "rejected", "deferred"):
            raise AppError("INVALID_DECISION_STATE", f"决定 {req.decision_id} 当前状态不能撤销。", 400)
        restored_reminders = list(decision.get("resolved_reminders", []))
        if restored_reminders:
            for old in workspace.get("history", {}).get("decisions", []) + workspace.get("current", {}).get("decisions", []):
                if old.get("id") in restored_reminders and old.get("resolved_by") == decision.get("id"):
                    old.pop("resolved_by", None)
            decision.pop("resolved_reminders", None)
            meta["restored_reminders"] = restored_reminders
        decision["state"] = "pending"
        for change in decision.get("changes", []):
            change["after"] = change.get("before", "")
        decision.pop("edited", None)
        decision.pop("final_summary", None)
        if decision.get("ai_reason"):
            decision["reason"] = decision["ai_reason"]
        decision.pop("user_reason", None)
    elif req.action == "confirm":
        if state != "pending":
            raise AppError("INVALID_DECISION_STATE", f"决定 {req.decision_id} 当前状态是「{state}」，只有待处理的决定可以确认。已生效内容未被改动。", 400)
        target_fields = [c["field"] for c in decision.get("changes", [])]
        _check_field_conflict(workspace, decision, target_fields)
        final_values = {c["field"]: c.get("proposed", "") for c in decision.get("changes", [])}
        criteria_changes = [
            c
            for c in decision.get("changes", [])
            if c.get("field") == "验收条件" and c.get("proposed", "") != c.get("before", "")
        ]
        if criteria_changes:
            task = _task_for(workspace, decision.get("task_id", ""))
            if not _has_acceptance_criteria_approval(workspace, decision, task):
                raise _criteria_approval_error(workspace, decision, "确认")
        acceptance_fields = [field for field, value in final_values.items() if permissions.contains_acceptance_claim(value)]
        if acceptance_fields or decision.get("acceptance_claim") or decision.get("requires_acceptance_confirmation"):
            task = _task_for(workspace, decision.get("task_id", ""))
            if not _has_acceptance_evidence(workspace, decision, task, acceptance_fields):
                raise _acceptance_error(workspace, decision, "确认")
            if not req.confirm_acceptance:
                raise AppError(
                    "ACCEPTANCE_CONFIRMATION_REQUIRED",
                    f"任务「{_task_label(workspace, decision.get('task_id', ''))}」涉及写入「已验收」类结论，"
                    "请先核对同一任务的项目负责人明确验收原话，并在页面勾选确认后再提交；"
                    "本次未写入任何字段，已确认的其他决定保留。",
                    400,
                )
            decision["requires_acceptance_confirmation"] = True
        for change in decision.get("changes", []):
            change["after"] = change.get("proposed", "")
        old_reminder = _find_related_reminder(workspace, decision)
        _resolve_old_reminder(old_reminder, decision)
        if old_reminder is not None:
            meta["resolved_reminder_ids"] = [old_reminder["id"]]
        decision["state"] = "confirmed"
        decision["final_summary"] = decision.get("summary", "")
        decision.pop("edited", None)
        reason = (req.reason or "").strip()
        if reason:
            decision["reason"] = reason
        decision.setdefault("ai_reason", decision.get("reason", ""))
    elif req.action == "modify":
        if state != "pending":
            raise AppError("INVALID_DECISION_STATE", f"决定 {req.decision_id} 当前状态是「{state}」，只有待处理的决定可以修改后确认。已生效内容未被改动。", 400)
        if not isinstance(req.changes, dict):
            raise AppError("INVALID_CHANGES", "修改后确认需要用 changes 给出整组字段的新值。", 400)
        target_fields = [c["field"] for c in decision.get("changes", [])]
        if set(req.changes.keys()) != set(target_fields):
            raise AppError(
                "INVALID_CHANGES",
                f"修改后确认必须一次给出整组字段的值：{'、'.join(target_fields)}；不能只改其中一部分。已生效内容未被改动。",
                400,
            )
        new_values: dict[str, str] = {}
        for field in target_fields:
            value = req.changes.get(field)
            if not isinstance(value, str) or not value.strip():
                raise AppError("INVALID_CHANGES", f"修改后的字段「{field}」不能为空。已生效内容未被改动。", 400)
            new_values[field] = value.strip()
        reason = _require_reason(req, "修改后确认")
        _check_field_conflict(workspace, decision, target_fields)
        criteria_changed = any(
            new_values[c["field"]] != c.get("before", "")
            for c in decision.get("changes", [])
            if c.get("field") == "验收条件"
        )
        if criteria_changed:
            task = _task_for(workspace, decision.get("task_id", ""))
            if not _has_acceptance_criteria_approval(workspace, decision, task):
                raise _criteria_approval_error(workspace, decision, "修改后确认")
        acceptance_fields = [field for field, value in new_values.items() if permissions.contains_acceptance_claim(value)]
        if acceptance_fields:
            task = _task_for(workspace, decision.get("task_id", ""))
            if not _has_acceptance_evidence(workspace, decision, task, acceptance_fields):
                raise _acceptance_error(workspace, decision, "修改后确认")
            if not req.confirm_acceptance:
                raise AppError(
                    "ACCEPTANCE_CONFIRMATION_REQUIRED",
                    f"任务「{_task_label(workspace, decision.get('task_id', ''))}」修改后的值涉及写入「已验收」类结论，"
                    "请先核对同一任务的项目负责人明确验收原话，并在页面勾选确认后再提交；"
                    "本次未写入任何字段，已确认的其他决定保留。",
                    400,
                )
            decision["requires_acceptance_confirmation"] = True
            decision["acceptance_claim"] = True
        else:
            # 改写为“尚未验收通过”等客观进展时，不再携带验收确认标记
            decision.pop("requires_acceptance_confirmation", None)
            if decision.get("acceptance_claim") and not any(
                permissions.contains_acceptance_claim(v) for v in new_values.values()
            ):
                decision.pop("acceptance_claim", None)
        previous_reason = decision.get("reason", "")
        decision.setdefault("ai_reason", previous_reason)
        edited = {}
        for change in decision.get("changes", []):
            field = change["field"]
            final_value = new_values[field]
            change["after"] = final_value
            if final_value != change.get("proposed", ""):
                edited[field] = final_value
        if edited:
            decision["edited"] = edited
        else:
            decision.pop("edited", None)
        decision["state"] = "modified"
        decision["reason"] = reason
        requested_summary = (req.summary or "").strip()
        decision["final_summary"] = requested_summary or _derive_final_summary(decision, new_values, reason)
        old_reminder = _find_related_reminder(workspace, decision)
        _resolve_old_reminder(old_reminder, decision)
        if old_reminder is not None:
            meta["resolved_reminder_ids"] = [old_reminder["id"]]
    elif req.action == "reject":
        if state != "pending":
            raise AppError("INVALID_DECISION_STATE", f"决定 {req.decision_id} 当前状态是「{state}」，只有待处理的决定可以否决。已生效内容未被改动。", 400)
        reason = _require_reason(req, "否决")
        decision.setdefault("ai_reason", decision.get("reason", ""))
        for change in decision.get("changes", []):
            change["after"] = change.get("before", "")
        decision["state"] = "rejected"
        decision["reason"] = reason
        decision.pop("edited", None)
        decision.pop("final_summary", None)
    elif req.action == "defer":
        if state != "pending":
            raise AppError("INVALID_DECISION_STATE", f"决定 {req.decision_id} 当前状态是「{state}」，只有待处理的决定可以暂缓。已生效内容未被改动。", 400)
        reason = _require_reason(req, "暂缓")
        decision.setdefault("ai_reason", decision.get("reason", ""))
        old_reminder = _find_related_reminder(workspace, decision)
        if old_reminder is not None:
            # 继续暂缓：不新增提醒，更新同一条旧提醒（原标识不变），保留新旧依据与原因历史；
            # 同时保存合并前快照，允许在本次合并后撤销。
            previous_old = copy.deepcopy(old_reminder)
            old_location = (
                "history"
                if old_reminder in workspace.get("history", {}).get("decisions", [])
                else "current"
            )
            old_list = workspace[old_location]["decisions"]
            old_index = old_list.index(old_reminder)
            decision_index = workspace["current"]["decisions"].index(decision)
            old_reason = old_reminder.get("reason", "")
            reason_history = [r for r in old_reminder.get("reason_history", []) if isinstance(r, str) and r]
            if old_reason and old_reason != reason and old_reason not in reason_history:
                reason_history.append(old_reason)
            if reason not in reason_history:
                reason_history.append(reason)
            old_reminder["reason_history"] = reason_history
            old_reminder["evidence_ids"] = list(
                dict.fromkeys(list(old_reminder.get("evidence_ids", [])) + list(decision.get("evidence_ids", [])))
            )
            old_reminder["summary"] = decision.get("summary", old_reminder.get("summary", ""))
            old_reminder["changes"] = copy.deepcopy(decision.get("changes", old_reminder.get("changes", [])))
            old_reminder["ai_reason"] = decision.get("ai_reason", decision.get("reason", ""))
            old_reminder["reason"] = reason
            if decision.get("uncertain_points"):
                old_reminder["uncertain_points"] = copy.deepcopy(decision["uncertain_points"])
            if decision in workspace["current"]["decisions"]:
                workspace["current"]["decisions"].remove(decision)
            merges = workspace["current"].setdefault("merges", [])
            merge_seq = next_number(merges, "MR")
            merge = {
                "id": f"MR{merge_seq}",
                "reminder_id": old_reminder["id"],
                "merged_from": decision["id"],
                "batch_id": workspace.get("batch_id"),
                "reminder_location": old_location,
                "reminder_index": old_index,
                "decision_index": decision_index,
                "previous_reminder": previous_old,
                "merged_decision": copy.deepcopy(decision),
                "created_at": now_iso(),
            }
            merges.append(merge)
            meta["merged_into"] = old_reminder["id"]
            meta["merged_from"] = decision["id"]
            meta["merge_id"] = merge["id"]
            workspace["current"]["exported"] = None
            workspace["revision"] += 1
            workspace["updated_at"] = now_iso()
            meta["merged_decision"] = old_reminder
            return old_reminder, meta
        for change in decision.get("changes", []):
            change["after"] = change.get("before", "")
        decision["state"] = "deferred"
        decision["reason"] = reason
        decision.pop("edited", None)
        decision.pop("final_summary", None)
    else:
        raise AppError("INVALID_ACTION", f"不支持的操作：{req.action}", 400)

    workspace["current"]["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return decision, meta


def split_decision(workspace: dict, decision_id: str, req: SplitDecisionRequest) -> list[dict]:
    """确认前拆开分组：按字段拆成多条决定，保留原证据、AI 理由与人工调整理由。"""
    decision = _find_decision(workspace, decision_id)
    if decision.get("state") != "pending":
        raise AppError(
            "INVALID_DECISION_STATE",
            f"决定 {decision_id} 当前状态是「{decision.get('state')}」，只有待处理的决定可以在确认前分开核对；"
            "已确认或已处置的内容请先撤销，页面上的其他决定保持不变。",
            400,
        )
    if not isinstance(req.groups, list) or len(req.groups) < 2:
        raise AppError(
            "INVALID_SPLIT",
            "分开核对至少需要两组字段；请把不同事实分到不同组。当前决定未被改动。",
            400,
        )
    changes_by_field = {c["field"]: c for c in decision.get("changes", [])}
    original_fields = [c["field"] for c in decision.get("changes", [])]
    flat: list[str] = []
    groups_clean: list[list[str]] = []
    for group in req.groups:
        if not isinstance(group, list) or not group:
            raise AppError("INVALID_SPLIT", "分开核对的每一组都至少要有一个字段。当前决定未被改动。", 400)
        cleaned: list[str] = []
        for field in group:
            if not isinstance(field, str) or field not in changes_by_field:
                raise AppError(
                    "INVALID_SPLIT",
                    f"字段「{field}」不在决定 {decision_id} 里；可拆分的字段是：{'、'.join(original_fields)}。当前决定未被改动。",
                    400,
                )
            if field in flat:
                raise AppError("INVALID_SPLIT", f"字段「{field}」被分到了多个组，请每个字段只放一组。当前决定未被改动。", 400)
            flat.append(field)
            cleaned.append(field)
        groups_clean.append(cleaned)
    if set(flat) != set(original_fields) or len(flat) != len(original_fields):
        missing = [f for f in original_fields if f not in flat]
        raise AppError(
            "INVALID_SPLIT",
            f"拆分必须覆盖原决定的全部字段（{'、'.join(original_fields)}），不能隐藏字段或漏掉：{'、'.join(missing)}。当前决定未被改动。",
            400,
        )
    if req.summaries is not None and (
        len(req.summaries) != len(groups_clean) or any(not str(s).strip() for s in req.summaries)
    ):
        raise AppError("INVALID_SPLIT", "自定义标题数量需要与分组数量一致且不能为空。当前决定未被改动。", 400)

    all_decs = all_decisions(workspace)
    next_k = next_number(all_decs, "K")
    old_list = workspace["current"]["decisions"]
    original_index = old_list.index(decision)
    adjustment_reason = (req.reason or "").strip()
    original_summary = decision.get("summary", "")
    related = decision.get("related_decision_id")
    new_decisions: list[dict] = []
    for group_index, fields in enumerate(groups_clean):
        did = decision["id"] if group_index == 0 else f"K{next_k}"
        if group_index > 0:
            next_k += 1
            while any(d.get("id") == did for d in all_decs + new_decisions):
                did = f"K{next_k}"
                next_k += 1
        group_changes = []
        for field in original_fields:
            if field in fields:
                group_changes.append(copy.deepcopy(changes_by_field[field]))
        if req.summaries is not None:
            summary = str(req.summaries[group_index]).strip()
        elif group_index == 0:
            summary = original_summary
        else:
            summary = f"{original_summary}（分开核对：{'、'.join(fields)}）"
        group_needs_acceptance = any(
            permissions.contains_acceptance_claim(c.get("proposed", "")) for c in group_changes
        )
        new_dec: dict = {
            "id": did,
            "task_id": decision.get("task_id"),
            "state": "pending",
            "summary": summary,
            "evidence_ids": list(dict.fromkeys(
                eid for change in group_changes for eid in permissions.field_evidence(decision, change["field"])
            )),
            "changes": group_changes,
            "reason": decision.get("reason", ""),
            "ai_reason": decision.get("ai_reason", decision.get("reason", "")),
            "origin": "current",
        }
        if group_index > 0:
            new_dec["split_from"] = decision["id"]
        if adjustment_reason:
            new_dec["adjustment_reason"] = adjustment_reason
        if decision.get("uncertain_points"):
            new_dec["uncertain_points"] = copy.deepcopy(decision["uncertain_points"])
        if group_index == 0 and related:
            new_dec["related_decision_id"] = related
        if group_needs_acceptance:
            new_dec["acceptance_claim"] = True
            new_dec["requires_acceptance_confirmation"] = True
        new_decisions.append(new_dec)

    old_list[original_index : original_index + 1] = new_decisions
    workspace["current"]["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return new_decisions


def unlink_reminder(workspace: dict, decision_id: str, req: UnlinkReminderRequest) -> dict:
    """旧接口（兼容）：等价于 relationship(related_decision_id=null)。"""
    return _set_relationship(workspace, decision_id, None, req.reason, require_existing_link=True)


def undo_merge(workspace: dict, reminder_id: str, req: UndoMergeRequest) -> tuple[dict, dict]:
    """撤销本批最近一次「继续暂缓」合并，恢复旧提醒与原来的待处理建议。"""
    merges = workspace.get("current", {}).setdefault("merges", [])
    index = None
    for i in range(len(merges) - 1, -1, -1):
        if isinstance(merges[i], dict) and merges[i].get("reminder_id") == reminder_id:
            index = i
            break
    if index is None:
        raise AppError(
            "MERGE_NOT_FOUND",
            f"当前批次没有找到对提醒 {reminder_id} 的本次合并记录，可能已经撤销或已进入下一批；"
            "当前提醒和决定保持不变。",
            404,
        )
    merge = merges.pop(index)
    previous = copy.deepcopy(merge.get("previous_reminder"))
    restored_decision = copy.deepcopy(merge.get("merged_decision"))
    if not isinstance(previous, dict) or not isinstance(restored_decision, dict):
        raise AppError("MERGE_RESTORE_FAILED", "合并快照数据不完整，无法撤销本次合并；当前内容未被改动。", 500)
    # 移除当前合并后的旧提醒，并在原位置放回合并前快照
    for list_name in ("history", "current"):
        lst = workspace[list_name]["decisions"]
        for i, item in enumerate(lst):
            if item.get("id") == reminder_id:
                lst.pop(i)
                break
    location = merge.get("reminder_location") if merge.get("reminder_location") in ("history", "current") else "history"
    target_list = workspace[location]["decisions"]
    idx = merge.get("reminder_index")
    if not isinstance(idx, int) or idx < 0 or idx > len(target_list):
        idx = len(target_list)
    target_list.insert(idx, previous)
    # 恢复被合并的原决定为待处理状态
    restored_decision["state"] = "pending"
    restored_decision["origin"] = "current"
    for change in restored_decision.get("changes", []):
        change["after"] = change.get("before", "")
    if restored_decision.get("ai_reason"):
        restored_decision["reason"] = restored_decision["ai_reason"]
    restored_decision.pop("final_summary", None)
    decision_list = workspace["current"]["decisions"]
    d_idx = merge.get("decision_index")
    if not isinstance(d_idx, int) or d_idx < 0 or d_idx > len(decision_list):
        d_idx = len(decision_list)
    if any(d.get("id") == restored_decision.get("id") for d in decision_list):
        raise AppError(
            "MERGE_RESTORE_CONFLICT",
            f"待恢复的决定 {restored_decision.get('id')} 已存在，无法撤销本次合并；当前内容未被改动。",
            409,
        )
    decision_list.insert(d_idx, restored_decision)
    workspace["current"]["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return previous, restored_decision


# ---------------------------------------------------------------------------
# 重新合组（regroup）与旧提醒改挂（relationship）
# 两项能力只调整本批待处理建议，不改任务表、不自动确认、不自动关闭旧提醒。
# ---------------------------------------------------------------------------


def _find_reminder_anywhere(workspace: dict, reminder_id: str) -> dict | None:
    for old in workspace.get("history", {}).get("decisions", []) + workspace.get("current", {}).get("decisions", []):
        if old.get("id") == reminder_id:
            return old
    return None


def _history_reminder(workspace: dict, reminder_id: str) -> dict | None:
    for old in workspace.get("history", {}).get("decisions", []):
        if old.get("id") == reminder_id:
            return old
    return None


def _current_evidence_keys(workspace: dict) -> set[str]:
    keys: set[str] = set()
    evidence_keys = workspace.get("current", {}).get("evidence_keys", {}) or {}
    for rec in (workspace.get("chat") or {}).get("records", []):
        mid = rec.get("编号", "")
        if mid:
            keys.add(evidence_keys.get(mid, mid))
    for value in evidence_keys.values():
        if isinstance(value, str) and value:
            keys.add(value)
    return keys


def _prune_unlinked_reminder_evidence(workspace: dict, decision: dict, old_reminder: dict | None) -> list[str]:
    """解除/改挂后，不再让旧提醒独有的原话充当新建议的写入依据。

    只移除同时满足：① 在旧提醒依据里 ② 不属于本批当前证据（含更正的版本键）的原话编号。
    """
    if not isinstance(old_reminder, dict):
        return []
    old_ids = {x for x in old_reminder.get("evidence_ids", []) if isinstance(x, str) and x}
    if not old_ids and old_reminder.get("state") == "deferred":
        # 源旧提醒没有单独列出依据时，至少不把历史独有原话继续借给新建议
        old_ids = {
            x for x in workspace.get("history", {}).get("quotes", {}) if isinstance(x, str) and x
        }
    if not old_ids:
        return []
    current_keys = _current_evidence_keys(workspace)
    candidates: list[str] = []
    for eid in decision.get("evidence_ids", []):
        if isinstance(eid, str) and eid in old_ids and eid not in current_keys and eid not in candidates:
            candidates.append(eid)
    for change in decision.get("changes", []):
        for eid in change.get("evidence_ids", []) or []:
            if isinstance(eid, str) and eid in old_ids and eid not in current_keys and eid not in candidates:
                candidates.append(eid)
    if not candidates:
        return []
    drop = set(candidates)
    decision["evidence_ids"] = [eid for eid in decision.get("evidence_ids", []) if eid not in drop]
    for change in decision.get("changes", []):
        if isinstance(change.get("evidence_ids"), list):
            kept = [eid for eid in change["evidence_ids"] if eid not in drop]
            if kept:
                change["evidence_ids"] = kept
            else:
                change.pop("evidence_ids", None)
    return candidates


def _append_relationship_history(
    decision: dict,
    from_id: str | None,
    to_id: str | None,
    reason: str,
    action: str,
    removed_evidence_ids: list[str],
) -> None:
    entry: dict = {
        "at": now_iso(),
        "action": action,
        "from_related_decision_id": from_id,
        "to_related_decision_id": to_id,
        "reason": reason,
    }
    if removed_evidence_ids:
        entry["removed_evidence_ids"] = list(removed_evidence_ids)
    history = decision.setdefault("relationship_history", [])
    if not isinstance(history, list):
        decision["relationship_history"] = [entry]
    else:
        history.append(entry)


def _set_relationship(
    workspace: dict,
    decision_id: str,
    related_decision_id: str | None,
    reason: str | None,
    require_existing_link: bool = False,
) -> dict:
    """显式设置/解除/改挂一条待处理建议与历史暂缓提醒的关系。

    - null：解除已有关系，旧提醒继续保留；
    - 字符串：关联到同一任务下另一条未解决的历史暂缓提醒；
    - 不修改任务表、不关闭/合并任何提醒、不设置 resolved_by；
    - 失败时整个操作不生效（不修改决定、提醒、修订号或导出快照）。
    """
    decision = _find_decision(workspace, decision_id)
    if decision.get("state") != "pending":
        raise AppError(
            "INVALID_DECISION_STATE",
            f"决定 {decision_id} 当前状态是「{decision.get('state')}」，只有待处理建议可以调整旧提醒关联；"
            "已确认或已处置的内容请先撤销，页面上的其他内容保持不变。",
            400,
        )
    old_related = decision.get("related_decision_id")
    old_related = old_related if isinstance(old_related, str) and old_related else None
    reason_clean = (reason or "").strip()

    if related_decision_id is not None:
        if not isinstance(related_decision_id, str) or not related_decision_id.strip():
            raise AppError(
                "INVALID_RELATIONSHIP",
                "related_decision_id 必须是历史暂缓提醒编号或 null；未做任何修改。",
                400,
            )
        target_id = related_decision_id.strip()
        if target_id == decision_id:
            raise AppError(
                "INVALID_RELATIONSHIP",
                f"决定 {decision_id} 不能把旧提醒关联指向自己；未做任何修改。",
                400,
            )
        target = _history_reminder(workspace, target_id)
        if target is None:
            exists_anywhere = _find_reminder_anywhere(workspace, target_id) is not None
            if exists_anywhere:
                raise AppError(
                    "INVALID_RELATED_REMINDER",
                    f"目标 {target_id} 不是历史暂缓提醒；只能改挂到上一批带入、仍未解决的历史暂缓提醒。未做任何修改。",
                    400,
                )
            raise AppError(
                "REMINDER_NOT_FOUND",
                f"找不到历史旧提醒 {target_id}；未做任何修改，原关联保持不变。",
                404,
            )
        if not is_active_deferred(target):
            if target.get("state") == "deferred" and target.get("resolved_by"):
                raise AppError(
                    "REMINDER_ALREADY_RESOLVED",
                    f"历史旧提醒 {target_id} 已经收起，不能作为改挂目标；未做任何修改，原关联保持不变。",
                    409,
                )
            raise AppError(
                "INVALID_RELATED_REMINDER",
                f"目标 {target_id} 当前不是未解决的暂缓提醒；未做任何修改，原关联保持不变。",
                400,
            )
        if target.get("task_id") != decision.get("task_id"):
            raise AppError(
                "INVALID_RELATED_REMINDER",
                f"历史旧提醒 {target_id} 属于任务 {target.get('task_id')}，不能跨任务改挂到 {decision.get('task_id')}；"
                "未做任何修改，原关联保持不变。",
                400,
            )
        for other in workspace.get("current", {}).get("decisions", []):
            if other is decision or other.get("id") == decision_id:
                continue
            if other.get("state") == "pending" and other.get("related_decision_id") == target_id:
                raise AppError(
                    "REMINDER_ALREADY_LINKED",
                    f"历史旧提醒 {target_id} 已被另一条待处理建议 {other.get('id')} 关联，一个旧提醒最多关联一条待处理建议；"
                    "未做任何修改，原关联保持不变。",
                    409,
                )
        removed_evidence_ids: list[str] = []
        if old_related and old_related != target_id:
            old_reminder = _find_reminder_anywhere(workspace, old_related)
            removed_evidence_ids = _prune_unlinked_reminder_evidence(workspace, decision, old_reminder)
        action = "link" if not old_related else ("reassign" if old_related != target_id else "keep")
        # 改挂/建立关系不改任何提醒对象；只改当前待处理决定
        decision["related_decision_id"] = target_id
        decision.pop("unlinked_reminder_id", None)
        decision.pop("unlinked_reason", None)
        if reason_clean:
            decision["relationship_reason"] = reason_clean
        _append_relationship_history(decision, old_related, target_id, reason_clean, action, removed_evidence_ids)
    else:
        if not old_related:
            raise AppError(
                "NO_LINKED_REMINDER",
                f"决定 {decision_id} 当前没有关联旧提醒，无需解除；其他内容未被改动。",
                400,
            )
        old_reminder = _find_reminder_anywhere(workspace, old_related)
        removed_evidence_ids = _prune_unlinked_reminder_evidence(workspace, decision, old_reminder)
        decision.pop("related_decision_id", None)
        decision["unlinked_reminder_id"] = old_related
        if reason_clean:
            decision["unlinked_reason"] = reason_clean
            decision["relationship_reason"] = reason_clean
        else:
            decision.pop("unlinked_reason", None)
        _append_relationship_history(decision, old_related, None, reason_clean, "unlink", removed_evidence_ids)

    workspace["current"]["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return decision


def relationship(workspace: dict, req: RelationshipRequest) -> dict:
    """显式建立/解除/改挂待处理建议与历史暂缓提醒的关系。"""
    return _set_relationship(workspace, req.decision_id, req.related_decision_id, req.reason)


def _regroup_source_snapshot(decision: dict) -> dict:
    snapshot = {
        "id": decision.get("id", ""),
        "task_id": decision.get("task_id", ""),
        "state": decision.get("state", ""),
        "summary": decision.get("summary", ""),
        "evidence_ids": list(decision.get("evidence_ids", [])),
    }
    for key in ("reason", "ai_reason", "related_decision_id", "adjustment_reason", "regroup_reason"):
        if isinstance(decision.get(key), str) and decision[key]:
            snapshot[key] = decision[key]
    return snapshot


def _derive_regroup_summary(task_id: str, group_fields: list[str], source_fields: dict, group_changes: list[dict]) -> str:
    if len(group_changes) == 1:
        change = group_changes[0]
        return f"{change['field']}改为「{change['proposed']}」"
    contributing = []
    for field in group_fields:
        dec = source_fields[field]["decision"]
        if dec.get("id") not in contributing:
            contributing.append(dec.get("id"))
    summaries: list[str] = []
    for sid in contributing:
        for field in group_fields:
            dec = source_fields[field]["decision"]
            if dec.get("id") == sid:
                s = str(dec.get("summary", "")).strip()
                if s and s not in summaries:
                    summaries.append(s)
                break
    if summaries:
        return "；".join(summaries)
    return f"{task_id} {'、'.join(group_fields)} 调整"


def regroup_decisions(workspace: dict, req: RegroupRequest) -> tuple[list[dict], dict]:
    """把同一任务、同一批的待处理建议按字段重新分组（合并误拆或拆开错合）。

    校验与生成全部在内存副本中完成后才替换；失败不修改决定、提醒、修订号或导出快照。
    新决定一律 pending、after=before；旧编号退出、新编号由服务端分配；原关联旧提醒需显式承接。
    """
    if not isinstance(req.decision_ids, list) or not req.decision_ids:
        raise AppError("INVALID_REGROUP", "重新合组至少需要指定一条待处理建议；未做任何修改。", 400)
    source_ids: list[str] = []
    for raw_id in req.decision_ids:
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise AppError("INVALID_REGROUP", "decision_ids 里含空或非字符串编号；未做任何修改。", 400)
        did = raw_id.strip()
        if did in source_ids:
            raise AppError("INVALID_REGROUP", f"decision_ids 重复出现 {did}；请每条规定只列一次。未做任何修改。", 400)
        source_ids.append(did)
    source_by_id: dict[str, dict] = {}
    sources: list[dict] = []
    for did in source_ids:
        decision = _find_decision(workspace, did)
        if decision.get("state") != "pending":
            raise AppError(
                "INVALID_DECISION_STATE",
                f"决定 {did} 当前状态是「{decision.get('state')}」，只有待处理建议可以重新合组；"
                "已处理的本批决定请先撤销，历史决定只读。未做任何修改。",
                400,
            )
        sources.append(decision)
        source_by_id[did] = decision
    task_ids = {d.get("task_id") for d in sources}
    if len(task_ids) != 1:
        raise AppError(
            "INVALID_REGROUP",
            "重新合组只能在同一任务内进行，不能把不同任务的建议合成一组；未做任何修改。",
            400,
        )
    task_id = next(iter(task_ids))
    source_fields: dict[str, dict] = {}
    for dec in sources:
        for change in dec.get("changes", []):
            field = change.get("field")
            if not isinstance(field, str) or not field:
                raise AppError("INVALID_REGROUP", f"决定 {dec['id']} 含无效字段，无法重新合组；未做任何修改。", 400)
            if field in source_fields:
                other_id = source_fields[field]["decision"]["id"]
                raise AppError(
                    "INVALID_REGROUP",
                    f"同字段冲突：字段「{field}」同时出现在决定 {other_id} 与 {dec['id']}，"
                    "不能靠合组互相覆盖；请先撤销或先处理其中一条。未做任何修改。",
                    400,
                )
            source_fields[field] = {"decision": dec, "change": change}
    if not source_fields:
        raise AppError("INVALID_REGROUP", "这些待处理建议没有可分配的字段；未做任何修改。", 400)
    if not isinstance(req.groups, list) or not req.groups:
        raise AppError("INVALID_REGROUP", "重新合组至少需要一个分组；未做任何修改。", 400)

    source_related_ids: list[str] = []
    for dec in sources:
        rid = dec.get("related_decision_id")
        if isinstance(rid, str) and rid and rid not in source_related_ids:
            source_related_ids.append(rid)

    assigned_fields: dict[str, int] = {}
    assigned_related: list[str] = []
    group_plans: list[dict] = []
    reason_clean = (req.reason or "").strip()
    all_fields_ordered = list(source_fields.keys())

    for gi, group in enumerate(req.groups):
        group_label = f"第 {gi + 1} 组"
        request_changes = group.changes if isinstance(group.changes, list) else []
        if not request_changes:
            raise AppError("INVALID_REGROUP", f"{group_label}没有字段；拒绝空组。未做任何修改。", 400)
        group_fields: list[str] = []
        group_changes: list[dict] = []
        group_evidence: list[str] = []
        for ch_req in request_changes:
            field = ch_req.field.strip() if isinstance(ch_req.field, str) else ""
            if not field:
                raise AppError("INVALID_REGROUP", f"{group_label}含空字段名；未做任何修改。", 400)
            if field not in source_fields:
                raise AppError(
                    "INVALID_REGROUP",
                    f"{group_label}含原决定里没有的字段「{field}」；可分配字段只有：{'、'.join(all_fields_ordered)}。未做任何修改。",
                    400,
                )
            if field in assigned_fields:
                raise AppError(
                    "INVALID_REGROUP",
                    f"字段「{field}」被重复分配到多个分组；每个原字段必须恰好出现一次。未做任何修改。",
                    400,
                )
            entry = source_fields[field]
            src_dec = entry["decision"]
            src_change = entry["change"]
            original_ev = [x for x in (src_change.get("evidence_ids") or []) if isinstance(x, str) and x]
            source_ev = [x for x in src_dec.get("evidence_ids", []) if isinstance(x, str) and x]
            req_ev = ch_req.evidence_ids
            if req_ev is None or (isinstance(req_ev, list) and len(req_ev) == 0):
                if original_ev:
                    resolved_ev = list(dict.fromkeys(original_ev))
                else:
                    raise AppError(
                        "INVALID_REGROUP",
                        f"字段「{field}」的原字段没有单列依据，请在 evidence_ids 中从源决定 {src_dec['id']} 已有依据里明确指定"
                        f"（可选：{'、'.join(source_ev) or '无'}）；不能省略依据或借用其他字段/决定。未做任何修改。",
                        400,
                    )
            else:
                if not isinstance(req_ev, list) or not all(isinstance(x, str) and x.strip() for x in req_ev):
                    raise AppError(
                        "INVALID_REGROUP",
                        f"{group_label}字段「{field}」的 evidence_ids 格式不对；未做任何修改。",
                        400,
                    )
                allowed = set(original_ev) if original_ev else set(source_ev)
                borrowed = [x.strip() for x in req_ev if x.strip() not in allowed]
                if borrowed:
                    allowed_desc = "、".join(sorted(allowed)) if allowed else "无"
                    raise AppError(
                        "INVALID_REGROUP",
                        f"字段「{field}」的指定依据包含不属于原字段/原决定的编号（{'、'.join(borrowed)}）；"
                        f"可追溯依据只能是：{allowed_desc}。不得借用其他字段、其他决定或旧提醒的原话；未做任何修改。",
                        400,
                    )
                resolved_ev = list(dict.fromkeys(x.strip() for x in req_ev))
            if not resolved_ev:
                raise AppError(
                    "INVALID_REGROUP",
                    f"字段「{field}」缺少可追溯原话依据；无法生成可核对的待处理建议。未做任何修改。",
                    400,
                )
            group_fields.append(field)
            group_changes.append(
                {
                    "field": field,
                    "before": src_change.get("before", ""),
                    "proposed": src_change.get("proposed", ""),
                    "after": src_change.get("before", ""),
                    "evidence_ids": resolved_ev,
                }
            )
            for eid in resolved_ev:
                if eid not in group_evidence:
                    group_evidence.append(eid)
            assigned_fields[field] = gi
        summary = group.summary.strip() if isinstance(group.summary, str) else ""
        if not summary:
            summary = _derive_regroup_summary(task_id, group_fields, source_fields, group_changes)
        if not summary:
            raise AppError("INVALID_REGROUP", f"{group_label}缺少摘要；未做任何修改。", 400)
        related_raw = group.related_decision_id
        if related_raw is not None and not isinstance(related_raw, str):
            raise AppError("INVALID_REGROUP", f"{group_label}的 related_decision_id 格式不对；未做任何修改。", 400)
        group_related = related_raw.strip() if isinstance(related_raw, str) and related_raw.strip() else None
        if group_related:
            if group_related not in source_related_ids:
                raise AppError(
                    "INVALID_REGROUP",
                    f"{group_label}指定了旧提醒关联 {group_related}，但源建议没有这个关联；"
                    "重新合组只能承接原有旧提醒关联，建立/改挂关系请使用关系接口。未做任何修改。",
                    400,
                )
            if group_related in assigned_related:
                raise AppError(
                    "REGROUP_REMINDER_REQUIRED",
                    f"旧提醒 {group_related} 被多个分组同时承接；一个旧提醒最多关联一条待处理决定。未做任何修改。",
                    400,
                )
            assigned_related.append(group_related)
        contributing_ids: list[str] = []
        for field in group_fields:
            sid = source_fields[field]["decision"]["id"]
            if sid not in contributing_ids:
                contributing_ids.append(sid)
        reasons: list[str] = []
        for sid in contributing_ids:
            src = source_by_id[sid]
            text = str(src.get("ai_reason") or src.get("reason") or "").strip()
            if text and text not in reasons:
                reasons.append(text)
        uncertain: list[str] = []
        for sid in contributing_ids:
            for point in source_by_id[sid].get("uncertain_points", []) or []:
                if isinstance(point, str) and point and point not in uncertain:
                    uncertain.append(point)
        group_plans.append(
            {
                "fields": group_fields,
                "changes": group_changes,
                "evidence_ids": group_evidence,
                "summary": summary,
                "related_decision_id": group_related,
                "contributing_ids": contributing_ids,
                "ai_reason": "；".join(reasons),
                "uncertain_points": uncertain,
            }
        )

    missing_fields = [f for f in all_fields_ordered if f not in assigned_fields]
    if missing_fields:
        raise AppError(
            "INVALID_REGROUP",
            f"分组遗漏了原字段：{'、'.join(missing_fields)}；每个原字段必须恰好分配一次。未做任何修改。",
            400,
        )
    # 同一次交接的绑定字段（责任人 + 截止日）不得拆到不同结果决定
    for source in sources:
        for locked_group in decision_locked_field_groups(source):
            target_groups = {assigned_fields.get(f) for f in locked_group if f in assigned_fields}
            if len(target_groups) > 1:
                raise AppError(
                    "INVALID_REGROUP",
                    f"决定 {source['id']} 的「{'」「'.join(locked_group)}」是同一交接的绑定字段，必须放在同一组；"
                    "如确属独立事实，请先撤销后用现有的分开核对流程并核对原话再处理。未做任何修改。",
                    400,
                )
    # 原旧提醒关联必须有唯一承接组，且目标未解决、同任务、未被其他待处理建议占用
    for rid in source_related_ids:
        occurrence = assigned_related.count(rid)
        if occurrence == 0:
            raise AppError(
                "REGROUP_REMINDER_REQUIRED",
                f"源建议关联的旧提醒 {rid} 需明确由哪一组承接；不能静默解除或关闭，也不能复制到多个分组。"
                "请在目标分组填写 related_decision_id，或用关系接口先解除关联；未做任何修改。",
                400,
            )
        reminder = _find_reminder_anywhere(workspace, rid)
        if reminder is None:
            raise AppError("REMINDER_NOT_FOUND", f"找不到原关联旧提醒 {rid}；未做任何修改。", 404)
        if not is_active_deferred(reminder):
            if reminder.get("state") == "deferred" and reminder.get("resolved_by"):
                raise AppError(
                    "REMINDER_ALREADY_RESOLVED",
                    f"原关联旧提醒 {rid} 已收起，不能承接新的待处理决定；未做任何修改。",
                    409,
                )
            raise AppError(
                "INVALID_RELATED_REMINDER",
                f"原关联的 {rid} 不是未解决的暂缓提醒；未做任何修改。",
                400,
            )
        if reminder.get("task_id") != task_id:
            raise AppError(
                "INVALID_RELATED_REMINDER",
                f"原关联旧提醒 {rid} 属于任务 {reminder.get('task_id')}，不能跨任务承接；未做任何修改。",
                400,
            )
        for other in workspace.get("current", {}).get("decisions", []):
            if other.get("id") in source_ids:
                continue
            if other.get("state") == "pending" and other.get("related_decision_id") == rid:
                raise AppError(
                    "REMINDER_ALREADY_LINKED",
                    f"原关联旧提醒 {rid} 已被另一条待处理建议 {other.get('id')} 占用；未做任何修改。",
                    409,
                )

    # 校验完成：生成新决定与分组记录（失败前的所有操作都在本地，不改 workspace）
    all_decs = all_decisions(workspace)
    next_k = next_number(all_decs, "K")
    new_decisions: list[dict] = []
    new_ids: list[str] = []
    for plan in group_plans:
        while any(d.get("id") == f"K{next_k}" for d in all_decs + new_decisions):
            next_k += 1
        new_id = f"K{next_k}"
        next_k += 1
        new_ids.append(new_id)
        # 验收确认标记按该组实际包含的字段值重新计算，不把 A 字段的验收证据/标记带到 B 组
        needs_acceptance = any(
            permissions.contains_acceptance_claim(c.get("proposed", "")) for c in plan["changes"]
        )
        new_decision: dict = {
            "id": new_id,
            "task_id": task_id,
            "state": "pending",
            "summary": plan["summary"],
            "evidence_ids": list(plan["evidence_ids"]),
            "changes": copy.deepcopy(plan["changes"]),
            "reason": plan["ai_reason"],
            "ai_reason": plan["ai_reason"],
            "origin": "current",
            "regroup_from": list(plan["contributing_ids"]),
        }
        if plan["related_decision_id"]:
            new_decision["related_decision_id"] = plan["related_decision_id"]
        if reason_clean:
            new_decision["regroup_reason"] = reason_clean
            new_decision["adjustment_reason"] = reason_clean
        if plan["uncertain_points"]:
            new_decision["uncertain_points"] = list(plan["uncertain_points"])
        if needs_acceptance:
            new_decision["acceptance_claim"] = True
            new_decision["requires_acceptance_confirmation"] = True
        new_decisions.append(new_decision)

    source_snapshots = [_regroup_source_snapshot(d) for d in sources]
    current = workspace["current"]
    regroup_seq = next_number(
        workspace.get("history", {}).get("regroup_records", []) + current.setdefault("regroup_records", []),
        "RG",
    )
    record = {
        "id": f"RG{regroup_seq}",
        "batch_id": workspace.get("batch_id"),
        "created_at": now_iso(),
        "reason": reason_clean,
        "replaced_decision_ids": list(source_ids),
        "decision_ids": list(new_ids),
        "groups": [
            {
                "decision_id": new_ids[i],
                "summary": plan["summary"],
                "fields": list(plan["fields"]),
                "evidence_ids": list(plan["evidence_ids"]),
                "related_decision_id": plan["related_decision_id"],
            }
            for i, plan in enumerate(group_plans)
        ],
        "source_decisions": source_snapshots,
    }
    source_set = set(source_ids)
    replaced_list: list[dict] = []
    inserted = False
    for dec in current.get("decisions", []):
        if dec.get("id") in source_set:
            if not inserted:
                replaced_list.extend(new_decisions)
                inserted = True
            continue
        replaced_list.append(dec)
    if not inserted:
        replaced_list.extend(new_decisions)
    current["decisions"] = replaced_list
    current.setdefault("regroup_records", []).append(record)
    current["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return new_decisions, {
        "replaced_decision_ids": list(source_ids),
        "decision_ids": list(new_ids),
        "regroup": record,
    }
