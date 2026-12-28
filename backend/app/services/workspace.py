from __future__ import annotations

from copy import deepcopy

from app.core.audit import now_iso
from app.core.errors import AppError
from app.services import history, permissions
from app.services.model_client import total_cost_if_known
from app.services.workspace_store import WorkspaceStore

TASK_FIELDS = history.TASK_FIELDS
CHAT_FIELDS = history.CHAT_FIELDS
CHANGEABLE_FIELDS = history.CHANGEABLE_FIELDS
EFFORT_CATEGORIES = ["整理", "核对", "交接", "追问", "回填", "返工"]


def version_keys(chat: dict | None, seen: dict) -> dict[str, str]:
    """再次导入更正版时也要定位到它自己的引文，不能回退到同号首版。"""
    keys = {}
    for rec in (chat or {}).get("records", []):
        mid = rec["编号"]
        previous = history.seen_fingerprints(seen, mid)
        if previous:
            fp = history.message_fingerprint(rec)
            if fp != previous[0]:
                keys[mid] = f"{mid}@{fp[:12]}"
    return keys


def known_evidence_ids(workspace: dict) -> set[str]:
    """仅允许引用实际存在的历史原话和本批消息，不能把新版同时当作已缺失的首版。"""
    keys = set(workspace.get("history", {}).get("quotes", {}) or {})
    current_keys = workspace.get("current", {}).get("evidence_keys", {}) or {}
    for rec in (workspace.get("chat") or {}).get("records", []):
        mid = rec.get("编号")
        if mid:
            keys.add(current_keys.get(mid, mid))
    return keys


def make_workspace(store: WorkspaceStore, task_table: dict, chat: dict | None = None) -> dict:
    workspace_id = store.new_id()
    hist = deepcopy(task_table["history"])
    for dec in hist.get("decisions", []):
        dec["origin"] = "history"
    for item in hist.get("items", []):
        item.setdefault("origin", "history")
    for risk in hist.get("risks", []):
        risk.setdefault("origin", "history")
    for item in hist.get("unchanged", []):
        item.setdefault("origin", "history")
    for act in hist.get("actions", []):
        act.setdefault("origin", "history")
    for corr in hist.get("deferred_corrections", []):
        corr.setdefault("origin", "history")

    chat_state = None
    if chat is not None:
        chat_state = {
            "filename": chat["filename"],
            "records": deepcopy(chat["records"]),
            "duplicate_count": chat.get("duplicate_count", 0),
            "raw_record_count": chat.get("raw_record_count", len(chat["records"])),
        }

    return {
        "schema_version": 1,
        "workspace_id": workspace_id,
        "batch_seq": 1,
        "batch_id": f"{workspace_id}-b1",
        "revision": 1,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "task_table": {
            "filename": task_table["filename"],
            "columns": list(task_table["columns"]),
            "tasks": deepcopy(task_table["tasks"]),
            "has_history": bool(task_table["has_history"]),
        },
        "chat": chat_state,
        "history": {
            "decisions": hist.get("decisions", []),
            "items": hist.get("items", []),
            "risks": hist.get("risks", []),
            "unchanged": hist.get("unchanged", []),
            "actions": hist.get("actions", []),
            "deferred_corrections": hist.get("deferred_corrections", []),
            "regroup_records": hist.get("regroup_records", []),
            "quotes": hist.get("quotes", {}),
            "seen": hist.get("seen", {}),
        },
        "current": {
            "decisions": [],
            "items": [],
            "risks": [],
            "unchanged": [],
            "actions": [],
            "action_suggestions": [],
            "deferred_corrections": [],
            "merges": [],
            "regroup_records": [],
            "analyzed_ids": [],
            "analysis": None,
            "analysis_attempted": False,
            "exported": None,
            "corrections": [],
            "evidence_keys": version_keys(chat_state, hist.get("seen", {})),
        },
        "metrics": {"analysis_runs": [], "batches": [], "effort": []},
        "warnings": list(task_table.get("warnings", [])),
    }


def attach_chat(workspace: dict, parsed_chat: dict) -> None:
    if workspace.get("chat") and workspace["chat"].get("records"):
        raise AppError(
            "CHAT_ALREADY_LOADED",
            "这个工作区已经载入了聊天记录。请先完成本批并导出，继续下一批后再上传新的聊天文件。",
            409,
        )
    workspace["chat"] = {
        "filename": parsed_chat["filename"],
        "records": parsed_chat["records"],
        "duplicate_count": parsed_chat["duplicate_count"],
        "raw_record_count": parsed_chat["raw_record_count"],
    }
    workspace["current"]["analysis_attempted"] = False
    workspace["current"]["analysis"] = None
    workspace["current"]["analyzed_ids"] = []
    workspace["current"]["evidence_keys"] = version_keys(
        workspace["chat"], workspace["history"]["seen"]
    )
    workspace["current"]["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()


def check_revision(workspace: dict, revision: int) -> None:
    if workspace.get("revision") != revision:
        raise AppError(
            "REVISION_CONFLICT",
            f"页面上的数据已经过期（当前修订号 {workspace.get('revision')}，你提交的是 {revision}）。"
            "本次提交未生效，已确认的决定、已收起的事项和本地草稿都保留在原处；请点「刷新工作区」后再重新核对提交。",
            409,
        )


def effective_tasks(workspace: dict) -> list[dict]:
    tasks = [dict(t) for t in workspace["task_table"]["tasks"]]
    by_id = {t["编号"]: t for t in tasks}
    for dec in workspace["current"]["decisions"]:
        if dec.get("state") not in ("confirmed", "modified"):
            continue
        task = by_id.get(dec.get("task_id", ""))
        if task is None:
            continue
        for change in dec.get("changes", []):
            field = change.get("field")
            if field in CHANGEABLE_FIELDS:
                task[field] = change.get("after", task.get(field, ""))
    return tasks


def is_active_deferred(decision: dict) -> bool:
    return decision.get("state") == "deferred" and not decision.get("resolved_by")


def is_open_item(item: dict) -> bool:
    return item.get("state", "open") != "closed"


def is_open_action(action: dict) -> bool:
    return action.get("state", "open") != "closed"


def decision_locked_field_groups(decision: dict) -> list[list[str]]:
    """同一次交接里一起变更的责任人/截止日属于绑定字段组。

    只有同一决定同时包含这两个字段、且两者共享同一原话依据时才视为绑定；
    用于预览提示与重新合组校验（不得把同一次交接拆到不同结果决定里）。
    """
    if not isinstance(decision, dict):
        return []
    changes = decision.get("changes", [])
    fields = {c.get("field") for c in changes if isinstance(c, dict)}
    if not {"责任人", "截止日"} <= fields:
        return []
    by_field = {c.get("field"): c for c in changes if isinstance(c, dict)}

    def evidence_of(field: str) -> set[str]:
        change = by_field.get(field) or {}
        ids = change.get("evidence_ids")
        if isinstance(ids, list) and ids:
            return {x for x in ids if isinstance(x, str)}
        return {x for x in decision.get("evidence_ids", []) if isinstance(x, str)}

    if evidence_of("责任人") & evidence_of("截止日"):
        return [["责任人", "截止日"]]
    return []


def locked_field_groups(workspace: dict) -> list[list[str]]:
    groups: list[list[str]] = []
    for dec in workspace.get("current", {}).get("decisions", []):
        if not isinstance(dec, dict) or dec.get("state") != "pending":
            continue
        for group in decision_locked_field_groups(dec):
            if group not in groups:
                groups.append(group)
    return groups


def all_decisions(workspace: dict) -> list[dict]:
    return workspace.get("history", {}).get("decisions", []) + workspace.get("current", {}).get("decisions", [])


def all_items(workspace: dict) -> list[dict]:
    return workspace.get("history", {}).get("items", []) + workspace.get("current", {}).get("items", [])


def all_risks(workspace: dict) -> list[dict]:
    return workspace.get("history", {}).get("risks", []) + workspace.get("current", {}).get("risks", [])


def all_actions(workspace: dict) -> list[dict]:
    return workspace.get("history", {}).get("actions", []) + workspace.get("current", {}).get("actions", [])


def all_deferred_corrections(workspace: dict) -> list[dict]:
    return workspace.get("history", {}).get("deferred_corrections", []) + workspace.get("current", {}).get(
        "deferred_corrections", []
    )


def next_number(entries: list[dict], prefix: str) -> int:
    highest = 0
    for entry in entries:
        ident = entry.get("id") if isinstance(entry, dict) else entry
        if isinstance(ident, str) and ident.startswith(prefix) and ident[len(prefix) :].isdigit():
            highest = max(highest, int(ident[len(prefix) :]))
    return highest + 1


def _old_decision_summaries(workspace: dict, record_id: str) -> list[dict]:
    result: list[dict] = []
    for dec in all_decisions(workspace):
        refs = list(dec.get("evidence_ids", []))
        for ch in dec.get("changes", []):
            refs.extend(ch.get("evidence_ids", []))
        if record_id in refs:
            item = {
                "id": dec.get("id"),
                "task_id": dec.get("task_id"),
                "state": dec.get("state"),
                "summary": dec.get("summary", ""),
                "reason": dec.get("reason", ""),
                "origin": dec.get("origin", "current"),
            }
            if dec.get("final_summary"):
                item["final_summary"] = dec["final_summary"]
            result.append(item)
    return result


def inspect_records(workspace: dict) -> dict:
    """把当前聊天记录分为：待分析材料（新记录 + 已确认的更正）、完全重复、未确认的同号变化。

    已明确暂缓的同号更正不会静默消失，它由 deferred_corrections 单独保留并在核对页提示；
    再次分析时不会重复要求处置。
    """
    seen = workspace.get("history", {}).get("seen", {}) or {}
    history_quotes = workspace.get("history", {}).get("quotes", {}) or {}
    current = workspace.get("current", {}) or {}
    corrections = {
        c.get("id"): c for c in current.get("corrections", []) if isinstance(c, dict) and c.get("id")
    }
    deferred_corr = {
        (c.get("record_id"), c.get("new_fingerprint"))
        for c in all_deferred_corrections(workspace)
        if isinstance(c, dict) and c.get("record_id")
    }
    records = (workspace.get("chat") or {}).get("records", []) or []
    materials: list[dict] = []
    seen_duplicates = 0
    changed: list[dict] = []
    deferred_handled = 0
    for rec in records:
        msg_id = rec.get("编号", "")
        fp = history.message_fingerprint(rec)
        if msg_id in seen:
            if history.seen_has(seen, msg_id, fp):
                seen_duplicates += 1
                continue
            correction = corrections.get(msg_id)
            if correction and correction.get("new_fingerprint") == fp:
                key = correction.get("evidence_key") or f"{msg_id}@{fp[:12]}"
                materials.append(
                    {
                        "record": rec,
                        "evidence_key": key,
                        "is_correction": True,
                        "old_fingerprints": list(correction.get("old_fingerprints", [])),
                        "old_quote": correction.get("old_quote"),
                        "new_fingerprint": fp,
                    }
                )
                continue
            if (msg_id, fp) in deferred_corr:
                deferred_handled += 1
                continue
            changed.append(
                {
                    "id": msg_id,
                    "new_record": rec,
                    "old_fingerprints": history.seen_fingerprints(seen, msg_id),
                    "old_quote": deepcopy(history_quotes.get(msg_id)),
                    "new_fingerprint": fp,
                    "evidence_key": f"{msg_id}@{fp[:12]}",
                    "old_decision_summaries": _old_decision_summaries(workspace, msg_id),
                }
            )
        else:
            materials.append(
                {
                    "record": rec,
                    "evidence_key": msg_id,
                    "is_correction": False,
                    "old_fingerprints": [],
                    "old_quote": None,
                    "new_fingerprint": fp,
                }
            )
    return {
        "materials": materials,
        "seen_duplicates": seen_duplicates,
        "changed": changed,
        "deferred_handled": deferred_handled,
    }


def record_status(workspace: dict) -> tuple[list[dict], int, list[str]]:
    """返回 (待分析的记录列表, 与 seen 完全重复的条数, 未确认的同号变化编号列表)。"""
    info = inspect_records(workspace)
    return (
        [m["record"] for m in info["materials"]],
        info["seen_duplicates"],
        [c["id"] for c in info["changed"]],
    )


def export_blockers(workspace: dict, info: dict | None = None) -> list[str]:
    reasons: list[str] = []
    chat = workspace.get("chat")
    if not chat or not chat.get("records"):
        reasons.append("MISSING_CHAT")
    current = workspace["current"]
    info = info or inspect_records(workspace)
    if info["changed"]:
        reasons.append("RECORD_CHANGED_NEEDS_REVIEW")
    if not current.get("analysis_attempted") or not current.get("analysis"):
        reasons.append("ANALYSIS_REQUIRED")
    elif info["materials"]:
        analyzed = set(current.get("analyzed_ids", []))
        if any(m["record"].get("编号") not in analyzed for m in info["materials"]):
            reasons.append("ANALYSIS_REQUIRED")
    if any(dec.get("state") == "pending" for dec in current.get("decisions", [])):
        reasons.append("UNRESOLVED_DECISIONS")
    return reasons


def _public_decision(decision: dict) -> dict:
    out = {
        "id": decision.get("id"),
        "task_id": decision.get("task_id"),
        "state": decision.get("state"),
        "summary": decision.get("summary", ""),
        "evidence_ids": list(decision.get("evidence_ids", [])),
        "changes": deepcopy(decision.get("changes", [])),
        "reason": decision.get("reason", ""),
    }
    for key in (
        "ai_reason",
        "edited",
        "uncertain_points",
        "related_decision_id",
        "requires_acceptance_confirmation",
        "auto_generated",
        "resolved_by",
        "resolved_reminders",
        "reason_history",
        "final_summary",
        "adjustment_reason",
        "split_from",
        "unlinked_reminder_id",
        "unlinked_reason",
        "user_reason",
        "regroup_from",
        "regroup_reason",
        "relationship_reason",
        "relationship_history",
    ):
        if decision.get(key) not in (None, False, "", []):
            out[key] = deepcopy(decision[key])
    if decision.get("acceptance_claim"):
        out["acceptance_claim"] = True
    return out


def _public_item(item: dict) -> dict:
    out = {
        "id": item.get("id"),
        "kind": item.get("kind"),
        "summary": item.get("summary", ""),
        "evidence_ids": list(item.get("evidence_ids", [])),
        "state": item.get("state", "open"),
    }
    for key in (
        "owner",
        "due",
        "questions",
        "reason",
        "auto_generated",
        "resolution",
        "resolution_evidence_ids",
        "closed_revision",
    ):
        if item.get(key) not in (None, "", []):
            out[key] = deepcopy(item[key])
    return out


def public_action(action: dict, origin: str | None = None) -> dict:
    out = {
        "id": action.get("id"),
        "task_id": action.get("task_id"),
        "summary": action.get("summary", ""),
        "owner": action.get("owner") or "未定",
        "due": action.get("due") or "未定",
        "evidence_ids": list(action.get("evidence_ids", [])),
        "state": action.get("state", "open"),
    }
    for key in (
        "reason",
        "resolution",
        "resolution_evidence_ids",
        "closed_revision",
        "auto_generated",
    ):
        if action.get(key) not in (None, "", []):
            out[key] = deepcopy(action[key])
    if origin:
        out["origin"] = origin
    elif action.get("origin"):
        out["origin"] = action["origin"]
    return out


def public_deferred_correction(entry: dict, origin: str | None = None) -> dict:
    out = {
        "record_id": entry.get("record_id"),
        "evidence_key": entry.get("evidence_key"),
        "new_fingerprint": entry.get("new_fingerprint"),
        "old_fingerprints": list(entry.get("old_fingerprints", [])),
        "reason": entry.get("reason", ""),
        "state": "deferred",
    }
    for key in ("old_quote", "batch_id"):
        if entry.get(key) not in (None, "", {}):
            out[key] = deepcopy(entry[key])
    if origin:
        out["origin"] = origin
    elif entry.get("origin"):
        out["origin"] = entry["origin"]
    return out


def _run_stats(runs: list[dict]) -> dict:
    calls = sum(int(r.get("calls") or 0) for r in runs)
    retries = sum(int(r.get("retries") or 0) for r in runs)
    duration = sum(int(r.get("duration_ms") or 0) for r in runs)
    inputs = [r.get("input_tokens") for r in runs if isinstance(r.get("input_tokens"), int)]
    outputs = [r.get("output_tokens") for r in runs if isinstance(r.get("output_tokens"), int)]
    cost = total_cost_if_known([r.get("cost") for r in runs if r.get("calls")])
    return {
        "model_calls": calls,
        "retries": retries,
        "duration_ms": duration,
        "input_tokens": sum(inputs) if inputs else None,
        "output_tokens": sum(outputs) if outputs else None,
        "cost": cost,
        "failures": sum(1 for r in runs if r.get("status") == "failed"),
    }


def _message_counts(workspace: dict, info: dict | None = None) -> tuple[int, int]:
    # 导出会把本批消息加入已见索引。展示和历史指标应使用分析时快照，
    # 而实际去重/导出拦截仍需使用最新的 inspect_records 结果。
    analysis = workspace["current"].get("analysis") or {}
    if "new_record_count" in analysis and "duplicate_count" in analysis:
        return analysis["new_record_count"], analysis["duplicate_count"]
    info = info or inspect_records(workspace)
    return len(info["materials"]), info["seen_duplicates"]


def _batch_business_counts(workspace: dict, info: dict | None = None) -> dict:
    current = workspace["current"]
    decisions = current.get("decisions", [])
    counts = {"pending": 0, "confirmed": 0, "modified": 0, "rejected": 0, "deferred": 0}
    for dec in decisions:
        state = dec.get("state")
        if state in counts:
            counts[state] += 1
    chat = workspace.get("chat") or {}
    _, seen_dup = _message_counts(workspace, info)
    return {
        "direct_adopted": counts["confirmed"],
        "modified": counts["modified"],
        "rejected": counts["rejected"],
        "deferred": counts["deferred"],
        "pending": counts["pending"],
        "changed_fields": sum(
            1
            for dec in decisions
            if dec.get("state") in ("confirmed", "modified")
            for ch in dec.get("changes", [])
            if ch.get("after", ch.get("before", "")) != ch.get("before", "")
        ),
        "file_duplicate_count": chat.get("duplicate_count", 0),
        "seen_duplicate_count": seen_dup,
        "duplicate_skipped": chat.get("duplicate_count", 0) + seen_dup,
        "message_count": len(chat.get("records", [])),
    }


def batch_snapshot(workspace: dict) -> dict:
    current = workspace["current"]
    metrics = workspace.setdefault("metrics", {"analysis_runs": [], "batches": [], "effort": []})
    runs = [r for r in metrics.get("analysis_runs", []) if r.get("batch_id") == workspace.get("batch_id")]
    stats = _run_stats(runs)
    business = _batch_business_counts(workspace)
    exported = current.get("exported") or {}
    return {
        "batch_id": workspace.get("batch_id"),
        "batch_seq": int(workspace.get("batch_seq", 1)),
        "exported_at": exported.get("exported_at"),
        "continued_at": now_iso(),
        **business,
        **stats,
    }


def build_metrics(workspace: dict, info: dict | None = None) -> dict:
    metrics = workspace.setdefault("metrics", {"analysis_runs": [], "batches": [], "effort": []})
    runs_all = [r for r in metrics.get("analysis_runs", []) if isinstance(r, dict)]
    current_runs = [r for r in runs_all if r.get("batch_id") == workspace.get("batch_id")]
    business = _batch_business_counts(workspace, info)
    current_stats = _run_stats(current_runs)
    current_batch = {
        "batch_id": workspace.get("batch_id"),
        "batch_seq": int(workspace.get("batch_seq", 1)),
        **business,
        **current_stats,
    }
    history_batches = [deepcopy(b) for b in metrics.get("batches", []) if isinstance(b, dict)]
    totals = {
        key: sum(int(b.get(key) or 0) for b in history_batches)
        + int(current_batch.get(key) or 0)
        for key in (
            "direct_adopted",
            "modified",
            "rejected",
            "deferred",
            "changed_fields",
            "duplicate_skipped",
            "model_calls",
            "retries",
            "duration_ms",
            "failures",
        )
    }
    # 未知费用留空：只有所有已发生调用的批次都有明确费用时才汇总
    called_batches = [
        b for b in history_batches + [current_batch] if int(b.get("model_calls") or 0) > 0
    ]
    totals["cost"] = total_cost_if_known([b.get("cost") for b in called_batches])
    for token_key in ("input_tokens", "output_tokens"):
        vals = [b.get(token_key) for b in history_batches if isinstance(b.get(token_key), int)]
        if isinstance(current_batch.get(token_key), int):
            vals.append(current_batch[token_key])
        totals[token_key] = sum(vals) if vals else None
    return {
        "current_batch": current_batch,
        "history_batches": history_batches,
        "totals": totals,
        "analysis_runs": deepcopy(runs_all),
        "effort": deepcopy(metrics.get("effort", [])),
    }


def build_ai_summary(workspace: dict, counts: dict | None = None, info: dict | None = None) -> dict:
    current = workspace["current"]
    chat = workspace.get("chat") or {}
    decisions = current.get("decisions", [])
    items = all_items(workspace)
    actions = all_actions(workspace)
    open_actions = [a for a in actions if is_open_action(a)]
    open_items = [i for i in items if is_open_item(i)]
    open_risks = current.get("risks", [])
    active_reminders = [d for d in all_decisions(workspace) if is_active_deferred(d)]
    deferred_corr = all_deferred_corrections(workspace)
    if counts is None:
        counts = {"pending": 0, "confirmed": 0, "modified": 0, "rejected": 0, "deferred": 0}
        for dec in decisions:
            state = dec.get("state")
            if state in counts:
                counts[state] += 1
    fields = sorted(
        {
            ch.get("field")
            for dec in decisions
            for ch in dec.get("changes", [])
            if isinstance(ch.get("field"), str)
        }
    )
    followup_people = sorted(
        {
            str(owner).strip()
            for owner in [a.get("owner") for a in open_actions] + [i.get("owner") for i in open_items]
            if str(owner or "").strip() and str(owner).strip() not in ("未定", "未指定", "无")
        }
    )
    new_count, seen_dup = _message_counts(workspace, info)
    open_total = len(open_actions) + len(open_items) + len(open_risks) + len(active_reminders) + len(deferred_corr)
    has_change_suggestions = counts.get("pending", 0) > 0
    no_change_work = len(decisions) == 0 and counts.get("pending", 0) == 0
    # 本批聊天和模型条目都没提到的任务，程序自动保留原值
    referenced_task_ids: set[str] = set()
    for entry in decisions + current.get("risks", []) + current.get("items", []) + current.get("actions", []) + current.get("unchanged", []):
        if entry.get("task_id"):
            referenced_task_ids.add(entry["task_id"])
    records_text = "\n".join(str(r.get("内容", "")) for r in chat.get("records", []))
    for task in workspace["task_table"].get("tasks", []):
        if permissions.task_identified_in_text(records_text, task):
            referenced_task_ids.add(task["编号"])
    unmentioned = [
        t["编号"] for t in workspace["task_table"].get("tasks", []) if t["编号"] not in referenced_task_ids
    ]
    headline = (
        f"{counts['pending']} 条建议待确认"
        if has_change_suggestions
        else ("本批无需改表，优先看谁需要跟进什么" if no_change_work else "本批改动已处理完")
    )
    return {
        "checked_message_count": len(chat.get("records", [])),
        "new_record_count": new_count,
        "skipped_duplicate_count": chat.get("duplicate_count", 0) + seen_dup,
        "file_duplicate_count": chat.get("duplicate_count", 0),
        "seen_duplicate_count": seen_dup,
        "pending_decisions": counts.get("pending", 0),
        "decided_count": sum(counts.get(k, 0) for k in ("confirmed", "modified", "rejected", "deferred")),
        "decision_count": len(decisions),
        "involved_fields": fields,
        "followup_people": followup_people,
        "open_actions": len(open_actions),
        "open_items": len(open_items),
        "open_risks": len(open_risks),
        "active_reminders": len(active_reminders),
        "deferred_corrections": len(deferred_corr),
        "open_followups": open_total,
        "has_change_suggestions": has_change_suggestions,
        "no_change_work": no_change_work,
        "unmentioned_task_ids": unmentioned,
        "headline": headline,
    }


def build_preview(workspace: dict) -> dict:
    chat = workspace.get("chat")
    records = deepcopy(chat["records"]) if chat else []
    info = inspect_records(workspace)
    new_count, seen_dup = _message_counts(workspace, info)
    changed_records = deepcopy(info["changed"])
    current = workspace["current"]
    hist = workspace["history"]

    decisions: list[dict] = []
    for dec in hist.get("decisions", []):
        item = _public_decision(dec)
        item["origin"] = "history"
        decisions.append(item)
    for dec in current.get("decisions", []):
        item = _public_decision(dec)
        item["origin"] = "current"
        decisions.append(item)

    counts = {"pending": 0, "confirmed": 0, "modified": 0, "rejected": 0, "deferred": 0}
    for dec in current.get("decisions", []):
        state = dec.get("state")
        if state in counts:
            counts[state] += 1

    items_all: list[dict] = []
    for item in hist.get("items", []):
        public = _public_item(item)
        public["origin"] = "history"
        items_all.append(public)
    for item in current.get("items", []):
        public = _public_item(item)
        public["origin"] = "current"
        items_all.append(public)

    actions_all: list[dict] = []
    for action in hist.get("actions", []):
        actions_all.append(public_action(action, "history"))
    for action in current.get("actions", []):
        actions_all.append(public_action(action, "current"))

    suggestions = [deepcopy(s) for s in current.get("action_suggestions", []) if isinstance(s, dict)]
    for suggestion in suggestions:
        suggestion.setdefault("origin", "current")

    deferred_corrections: list[dict] = []
    for corr in hist.get("deferred_corrections", []):
        deferred_corrections.append(public_deferred_correction(corr, "history"))
    for corr in current.get("deferred_corrections", []):
        deferred_corrections.append(public_deferred_correction(corr, "current"))

    risks_all: list[dict] = []
    for risk in hist.get("risks", []):
        public = deepcopy(risk)
        public["origin"] = "history"
        risks_all.append(public)
    for risk in current.get("risks", []):
        public = deepcopy(risk)
        public["origin"] = "current"
        risks_all.append(public)

    unchanged_all: list[dict] = []
    for entry in hist.get("unchanged", []):
        public = deepcopy(entry)
        public["origin"] = "history"
        unchanged_all.append(public)
    for entry in current.get("unchanged", []):
        public = deepcopy(entry)
        public["origin"] = "current"
        unchanged_all.append(public)

    blockers = export_blockers(workspace, info)
    task_filename = workspace["task_table"].get("filename")
    exported = current.get("exported")
    undeletable_merges = [
        {
            "reminder_id": m.get("reminder_id"),
            "merged_from": m.get("merged_from"),
            "batch_id": m.get("batch_id"),
        }
        for m in current.get("merges", [])
        if isinstance(m, dict)
    ]
    regroup_records = []
    for rec in hist.get("regroup_records", []):
        public = deepcopy(rec)
        public["origin"] = "history"
        regroup_records.append(public)
    for rec in current.get("regroup_records", []):
        public = deepcopy(rec)
        public["origin"] = "current"
        regroup_records.append(public)
    return {
        "workspace_id": workspace["workspace_id"],
        "batch_id": workspace["batch_id"],
        "batch_seq": int(workspace.get("batch_seq", 1)),
        "revision": workspace["revision"],
        **({"company_sources": deepcopy(workspace["company_sources"])} if workspace.get("company_sources") else {}),
        "files": {
            "task_table": (
                {"name": task_filename, "task_count": len(workspace["task_table"].get("tasks", []))}
                if task_filename
                else None
            ),
            "chat": (
                {
                    "name": chat.get("filename"),
                    "record_count": len(chat.get("records", [])),
                    "duplicate_count": chat.get("duplicate_count", 0),
                    "raw_record_count": chat.get("raw_record_count", len(chat.get("records", []))),
                }
                if chat
                else None
            ),
        },
        "columns": {
            "task_table": list(workspace["task_table"].get("columns") or TASK_FIELDS),
            "chat": list(CHAT_FIELDS),
        },
        "tasks": effective_tasks(workspace),
        "chats": records,
        "chat_duplicate_count": chat.get("duplicate_count", 0) if chat else 0,
        "seen_duplicate_count": seen_dup,
        "new_record_count": new_count,
        "changed_record_ids": [c["id"] for c in changed_records],
        "changed_records": changed_records,
        "evidence_keys": deepcopy(current.get("evidence_keys", {})),
        "history": {
            "has_history": bool(workspace["task_table"].get("has_history")),
            "deferred": [
                {**_public_decision(d), "origin": "history"}
                for d in hist.get("decisions", [])
                if is_active_deferred(d)
            ],
            "items": [_public_item(i) for i in hist.get("items", [])],
            "actions": [public_action(a, "history") for a in hist.get("actions", [])],
            "deferred_corrections": [
                public_deferred_correction(c, "history") for c in hist.get("deferred_corrections", [])
            ],
            "regroup_records": deepcopy(hist.get("regroup_records", [])),
            "risks": deepcopy(hist.get("risks", [])),
            "unchanged": deepcopy(hist.get("unchanged", [])),
            "seen_count": len(hist.get("seen", {})),
            "quotes": deepcopy(hist.get("quotes", {})),
        },
        "warnings": list(workspace.get("warnings", [])),
        "decisions": decisions,
        "items": items_all,
        "actions": actions_all,
        "action_suggestions": suggestions,
        "deferred_corrections": deferred_corrections,
        "merges": undeletable_merges,
        "regroup_records": regroup_records,
        "locked_field_groups": locked_field_groups(workspace),
        "risks": risks_all,
        "unchanged": unchanged_all,
        "counts": counts,
        "analysis": deepcopy(current.get("analysis")),
        "ai_summary": build_ai_summary(workspace, counts, info),
        "practice": bool(workspace.get("practice")),
        "activity": deepcopy(current.get("activity", [])),
        "metrics": build_metrics(workspace, info),
        "can_export": len(blockers) == 0,
        "blocking_reasons": blockers,
        "exported": {
            "available": bool(exported),
            "snapshot_revision": (exported or {}).get("snapshot_revision"),
            "exported_at": (exported or {}).get("exported_at"),
        },
    }
