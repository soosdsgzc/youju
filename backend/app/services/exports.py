from __future__ import annotations

import copy
import csv
import io
import json

from app.core.audit import now_iso
from app.core.errors import AppError
from app.services import history
from app.services.workspace import (
    all_actions,
    all_deferred_corrections,
    batch_snapshot,
    effective_tasks,
    is_active_deferred,
    is_open_action,
    is_open_item,
    record_status,
)

TASK_FIELDS = history.TASK_FIELDS


def quote_lookup(workspace: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for qid, quote in workspace.get("history", {}).get("quotes", {}).items():
        if isinstance(quote, dict):
            entry = {
                "time": quote.get("time", ""),
                "source": quote.get("source", ""),
                "content": quote.get("content", ""),
            }
            if isinstance(quote.get("batch"), str) and quote["batch"]:
                entry["batch"] = quote["batch"]
            result[qid] = entry
    evidence_keys = workspace.get("current", {}).get("evidence_keys", {}) or {}
    for rec in (workspace.get("chat") or {}).get("records", []):
        mid = rec.get("编号", "")
        if mid:
            key = evidence_keys.get(mid, mid)
            if key not in result:
                result[key] = {
                    "time": rec.get("时间", ""),
                    "source": rec.get("来源", ""),
                    "content": rec.get("内容", ""),
                    "batch": workspace.get("batch_id", ""),
                }
            # 同号旧原话已有历史批次标注时保留旧版本，不用当前重导覆盖
    return result


def _serialize_decision(decision: dict) -> dict:
    changes = []
    for change in decision.get("changes", []):
        item = {
            "field": change.get("field", ""),
            "before": change.get("before", ""),
            "proposed": change.get("proposed", ""),
            "after": change.get("after", ""),
        }
        if change.get("edited"):
            item["edited"] = copy.deepcopy(change["edited"])
        if change.get("evidence_ids"):
            item["evidence_ids"] = list(change["evidence_ids"])
        changes.append(item)
    out = {
        "id": decision.get("id", ""),
        "state": decision.get("state", ""),
        "summary": decision.get("summary", ""),
        "evidence_ids": list(decision.get("evidence_ids", [])),
        "changes": changes,
        "reason": decision.get("reason", ""),
    }
    if decision.get("edited"):
        out["edited"] = copy.deepcopy(decision["edited"])
    if decision.get("ai_reason") and decision.get("ai_reason") != decision.get("reason"):
        out["ai_reason"] = decision["ai_reason"]
    if decision.get("uncertain_points"):
        out["uncertain_points"] = list(decision["uncertain_points"])
    if decision.get("related_decision_id"):
        out["related_decision_id"] = decision["related_decision_id"]
    if decision.get("acceptance_claim"):
        out["acceptance_claim"] = True
    if decision.get("resolved_by"):
        out["resolved_by"] = decision["resolved_by"]
    if decision.get("resolved_reminders"):
        out["resolved_reminders"] = list(decision["resolved_reminders"])
    if decision.get("reason_history"):
        out["reason_history"] = list(decision["reason_history"])
    for key in (
        "final_summary",
        "adjustment_reason",
        "split_from",
        "unlinked_reminder_id",
        "unlinked_reason",
        "regroup_reason",
        "relationship_reason",
    ):
        if isinstance(decision.get(key), str) and decision[key]:
            out[key] = decision[key]
    if isinstance(decision.get("regroup_from"), list):
        ids = [x for x in decision["regroup_from"] if isinstance(x, str) and x]
        if ids:
            out["regroup_from"] = list(dict.fromkeys(ids))
    if isinstance(decision.get("relationship_history"), list) and decision["relationship_history"]:
        out["relationship_history"] = copy.deepcopy(decision["relationship_history"])
    if decision.get("requires_acceptance_confirmation"):
        out["requires_acceptance_confirmation"] = True
    return out


def _serialize_item(item: dict) -> dict:
    out: dict = {
        "id": item.get("id", ""),
        "kind": item.get("kind", ""),
        "summary": item.get("summary", ""),
        "evidence_ids": list(item.get("evidence_ids", [])),
    }
    if item.get("kind") == "to_create":
        out["owner"] = item.get("owner") or "未定"
        out["due"] = item.get("due") or "未定"
    else:
        out["questions"] = list(item.get("questions", []))
    if item.get("reason"):
        out["reason"] = item["reason"]
    if item.get("state", "open") == "closed":
        out["state"] = "closed"
        if item.get("resolution"):
            out["resolution"] = item["resolution"]
        if item.get("resolution_evidence_ids"):
            out["resolution_evidence_ids"] = list(item["resolution_evidence_ids"])
        if isinstance(item.get("closed_revision"), int):
            out["closed_revision"] = item["closed_revision"]
    return out


def _serialize_risk(risk: dict) -> dict:
    out: dict = {}
    if risk.get("id"):
        out["id"] = risk["id"]
    out["task_id"] = risk.get("task_id", "")
    out["summary"] = risk.get("summary", "")
    out["evidence_ids"] = list(risk.get("evidence_ids", []))
    if risk.get("next_action"):
        out["next_action"] = risk["next_action"]
    return out


def _serialize_action(action: dict) -> dict:
    out: dict = {
        "id": action.get("id", ""),
        "summary": action.get("summary", ""),
        "owner": action.get("owner") or "未定",
        "due": action.get("due") or "未定",
        "evidence_ids": list(action.get("evidence_ids", [])),
    }
    if action.get("task_id"):
        out["task_id"] = action["task_id"]
    if action.get("reason"):
        out["reason"] = action["reason"]
    if action.get("state", "open") == "closed":
        out["state"] = "closed"
        if action.get("resolution"):
            out["resolution"] = action["resolution"]
        if action.get("resolution_evidence_ids"):
            out["resolution_evidence_ids"] = list(action["resolution_evidence_ids"])
        if isinstance(action.get("closed_revision"), int):
            out["closed_revision"] = action["closed_revision"]
    return out


def _serialize_deferred_correction(entry: dict) -> dict:
    out: dict = {
        "record_id": entry.get("record_id", ""),
        "evidence_key": entry.get("evidence_key", ""),
        "new_fingerprint": entry.get("new_fingerprint", ""),
        "old_fingerprints": list(entry.get("old_fingerprints", [])),
        "reason": entry.get("reason", ""),
        "state": "deferred",
    }
    if isinstance(entry.get("old_quote"), dict):
        out["old_quote"] = copy.deepcopy(entry["old_quote"])
    if entry.get("batch_id"):
        out["batch_id"] = entry["batch_id"]
    return out


def _serialize_regroup_record(record: dict) -> dict:
    out: dict = {
        "id": record.get("id", ""),
        "replaced_decision_ids": list(record.get("replaced_decision_ids", [])),
        "decision_ids": list(record.get("decision_ids", [])),
        "groups": copy.deepcopy(record.get("groups", [])),
        "source_decisions": copy.deepcopy(record.get("source_decisions", [])),
    }
    for key in ("batch_id", "created_at", "reason"):
        if isinstance(record.get(key), str) and record[key]:
            out[key] = record[key]
    return out


def render_task_table_csv(tasks: list[dict], decisions_by_task: dict[str, list[dict]], sheet: dict, carrier_id: str) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(TASK_FIELDS + [history.HISTORY_COLUMN])
    for task in tasks:
        task_id = task["编号"]
        obj: dict = {
            "v": 1,
            "task_id": task_id,
            "decisions": [_serialize_decision(d) for d in decisions_by_task.get(task_id, [])],
        }
        if task_id == carrier_id:
            obj["sheet"] = sheet
        row = [task.get(field, "") for field in TASK_FIELDS] + [
            json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        ]
        writer.writerow(row)
    return "\ufeff" + buffer.getvalue()


def _quote_block(eid: str, quotes: dict[str, dict]) -> str:
    quote = quotes.get(eid)
    if not quote:
        return f"> {eid}（仅存摘要，未载入原话）"
    content = history.normalize_newlines(quote.get("content", ""))
    lines = content.split("\n")
    batch = quote.get("batch") or "历史批次"
    header = f"> {eid} · {quote.get('time', '')} · {quote.get('source', '')} · 批次：{batch}"
    body = "\n".join(("> " + line) if line else ">" for line in lines)
    return header + "\n" + body


def _evidence_text(ids: list[str]) -> str:
    return f"依据：{'、'.join(ids) if ids else '无'}"


def render_change_note(
    workspace: dict,
    tasks: list[dict],
    quotes: dict[str, dict],
    exported_at: str,
    batch_id: str,
) -> str:
    task_by_id = {t["编号"]: t for t in tasks}
    current = workspace["current"]
    hist = workspace["history"]

    def label(task_id: str) -> str:
        task = task_by_id.get(task_id, {})
        return f"{task_id} {task.get('工作项', '')}".strip()

    lines: list[str] = [
        f"# 变更说明 · {batch_id}",
        "",
        f"> 生成时间：{exported_at}",
        "> 同一修订导出的任务表与本文说明内容一致。已生效的改动见「已确认的改动」；其他小节为未生效建议或仍需跟进的事项。",
        "",
    ]

    # 已确认的改动
    lines.append("## 已确认的改动")
    lines.append("")
    confirmed = [d for d in current.get("decisions", []) if d.get("state") in ("confirmed", "modified")]
    if not confirmed:
        lines.append("无。")
    for dec in confirmed:
        tag = "修改后确认" if dec.get("state") == "modified" else "已确认"
        # 结论标题以最终处理结果为准；人工改写后，原 AI 建议只放进对照记录
        final_summary = dec.get("final_summary") or dec.get("summary", "")
        lines.append(f"**{label(dec['task_id'])}**　{tag}：{final_summary}")
        if dec.get("state") == "modified" or final_summary != dec.get("summary", ""):
            lines.append(f"- 对照记录（AI 原建议，仅供核对）：{dec.get('summary', '')}")
            if dec.get("adjustment_reason"):
                lines.append(f"- 调整理由：{dec['adjustment_reason']}")
        for change in dec.get("changes", []):
            text = f"- {change['field']}：{change.get('before', '')} → **{change.get('after', '')}**"
            if dec.get("state") == "modified" and change.get("after") != change.get("proposed"):
                text += f"（AI 原建议：{change.get('proposed', '')}）"
            lines.append(text)
        lines.append(f"- 理由：{dec.get('reason', '') or '（未填写）'}")
        lines.append(f"- {_evidence_text(dec.get('evidence_ids', []))}")
        lines.append("")

    # 跟进动作
    lines.append("## 跟进动作")
    lines.append("")
    actions_cur = [a for a in current.get("actions", []) if is_open_action(a)]
    actions_hist = [a for a in hist.get("actions", []) if is_open_action(a)]
    if not actions_cur and not actions_hist:
        lines.append("无。")
    for tag, group in (("本批", actions_cur), ("上批结转", actions_hist)):
        for action in group:
            lines.append(
                f"**{label(action.get('task_id') or '') if action.get('task_id') else '全表'}**　"
                f"{tag}：{action.get('summary', '')}"
            )
            lines.append(
                f"- 跟进人：{action.get('owner') or '未定'}；时间：{action.get('due') or '未定'}"
            )
            if action.get("reason"):
                lines.append(f"- 说明：{action['reason']}")
            lines.append(f"- {_evidence_text(action.get('evidence_ids', []))}")
            lines.append("- 下一步：按此跟进；有新依据时在核对页确认收起，已收起事项只留历史")
            seen_quotes: set[str] = set()
            for eid in action.get("evidence_ids", []):
                if eid in quotes and eid not in seen_quotes:
                    lines.append(_quote_block(eid, quotes))
                    seen_quotes.add(eid)
            lines.append("")
    closed_actions = [
        a
        for a in workspace.get("history", {}).get("actions", []) + current.get("actions", [])
        if not is_open_action(a)
    ]
    if closed_actions:
        lines.append("> 已收起的跟进动作只保留在核对记录历史与页面归档中，下一批不再催办。")
        lines.append("")

    # 否决和保持原因
    lines.append("## 否决和保持原因")
    lines.append("")
    rejected = [d for d in current.get("decisions", []) if d.get("state") == "rejected"]
    unchanged_cur = current.get("unchanged", [])
    risks_cur = current.get("risks", [])
    risks_hist = hist.get("risks", [])
    if not (rejected or unchanged_cur or risks_cur or risks_hist):
        lines.append("无。")
    for dec in rejected:
        lines.append(f"**{label(dec['task_id'])}**　已否决：{dec.get('summary', '')}")
        for change in dec.get("changes", []):
            lines.append(
                f"- {change['field']}：保持「{change.get('before', '')}」；未采用建议「{change.get('proposed', '')}」"
            )
        lines.append(f"- 理由：{dec.get('reason', '')}")
        lines.append(f"- {_evidence_text(dec.get('evidence_ids', []))}")
        lines.append("")
    for risk in risks_cur:
        lines.append(f"**{label(risk.get('task_id', ''))}**　风险提示：{risk.get('summary', '')}")
        if risk.get("next_action"):
            lines.append(f"- 下一步：{risk['next_action']}")
        lines.append(f"- {_evidence_text(risk.get('evidence_ids', []))}")
        lines.append("")
    for risk in risks_hist:
        lines.append(f"**{label(risk.get('task_id', ''))}**　风险提示（上批结转）：{risk.get('summary', '')}")
        if risk.get("next_action"):
            lines.append(f"- 下一步：{risk['next_action']}")
        lines.append(f"- {_evidence_text(risk.get('evidence_ids', []))}")
        lines.append("")
    for item in unchanged_cur:
        lines.append(f"**{label(item.get('task_id', ''))}**　保持原样：{item.get('reason', '')}")
        lines.append(f"- {_evidence_text(item.get('evidence_ids', []))}")
        lines.append("")

    # 暂缓事项
    lines.append("## 暂缓事项")
    lines.append("")
    deferred_cur = [d for d in current.get("decisions", []) if is_active_deferred(d)]
    deferred_hist = [d for d in hist.get("decisions", []) if is_active_deferred(d)]
    if not deferred_cur and not deferred_hist:
        lines.append("无。")
    for tag, group in (("本批暂缓", deferred_cur), ("上批结转提醒", deferred_hist)):
        for dec in group:
            lines.append(f"**{label(dec['task_id'])}**　{tag}：{dec.get('summary', '')}")
            for change in dec.get("changes", []):
                lines.append(
                    f"- {change['field']}：保留「{change.get('before', '')}」；未采用建议「{change.get('proposed', '')}」"
                )
            reason_history = dec.get("reason_history") or []
            if reason_history:
                for old_reason in reason_history:
                    if old_reason and old_reason != dec.get("reason", ""):
                        lines.append(f"- 原暂缓原因：{old_reason}")
                lines.append(f"- 本次暂缓原因：{dec.get('reason', '')}")
            else:
                lines.append(f"- 暂缓原因：{dec.get('reason', '')}")
            lines.append(f"- {_evidence_text(dec.get('evidence_ids', []))}")
            lines.append("- 下一步：下一批继续提醒；有新依据时合并核对")
            seen_quotes: set[str] = set()
            for eid in dec.get("evidence_ids", []):
                if eid in quotes and eid not in seen_quotes:
                    lines.append(_quote_block(eid, quotes))
                    seen_quotes.add(eid)
            lines.append("")

    # 暂缓的更正
    lines.append("## 暂缓的更正")
    lines.append("")
    deferred_corr = all_deferred_corrections(workspace)
    if not deferred_corr:
        lines.append("无。")
    for corr in deferred_corr:
        record_id = corr.get("record_id", "")
        lines.append(f"**记录 {record_id}**　同号更正（暂缓，原表未改）")
        lines.append(f"- 暂缓原因：{corr.get('reason', '')}")
        old_key = record_id
        new_key = corr.get("evidence_key", "")
        lines.append(f"- 原话对照：旧版本 {old_key}；新版本 {new_key}")
        if old_key in quotes:
            lines.append(_quote_block(old_key, quotes))
        elif corr.get("old_quote"):
            old_q = corr["old_quote"]
            lines.append(
                f"> {old_key} · {old_q.get('time', '')} · {old_q.get('source', '')} · 批次：{old_q.get('batch') or '历史批次'}"
            )
        if new_key in quotes:
            lines.append(_quote_block(new_key, quotes))
        lines.append("- 下一步：保留待核对，未采用新内容；可在后续批次重新给出处置意见")
        lines.append("")

    # 待建任务
    lines.append("## 待建任务")
    lines.append("")
    create_cur = [i for i in current.get("items", []) if i.get("kind") == "to_create" and is_open_item(i)]
    create_hist = [i for i in hist.get("items", []) if i.get("kind") == "to_create" and is_open_item(i)]
    if not create_cur and not create_hist:
        lines.append("无。")
    for tag, group in (("", create_cur), ("（上批结转）", create_hist)):
        for item in group:
            lines.append(
                f"**{item.get('summary', '')}**{tag}　责任人：{item.get('owner', '未定')}；截止日：{item.get('due', '未定')}"
            )
            if item.get("reason"):
                lines.append(f"- 说明：{item['reason']}")
            lines.append(f"- {_evidence_text(item.get('evidence_ids', []))}")
            lines.append("- 下一步：独立跟进，不写入任务表行")
            for eid in item.get("evidence_ids", []):
                if eid in quotes:
                    lines.append(_quote_block(eid, quotes))
            lines.append("")

    # 待核实线索
    lines.append("## 待核实线索")
    lines.append("")
    verify_cur = [i for i in current.get("items", []) if i.get("kind") == "to_verify" and is_open_item(i)]
    verify_hist = [i for i in hist.get("items", []) if i.get("kind") == "to_verify" and is_open_item(i)]
    if not verify_cur and not verify_hist:
        lines.append("无。")
    for tag, group in (("", verify_cur), ("（上批结转）", verify_hist)):
        for item in group:
            lines.append(f"**{item.get('summary', '')}**{tag}")
            for question in item.get("questions", []):
                lines.append(f"- 待补充：{question}")
            if item.get("reason"):
                lines.append(f"- 说明：{item['reason']}")
            lines.append(f"- {_evidence_text(item.get('evidence_ids', []))}")
            lines.append("- 下一步：请知情人补充事实后再归属，不猜归属、不改动任务表")
            for eid in item.get("evidence_ids", []):
                if eid in quotes:
                    lines.append(_quote_block(eid, quotes))
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _combine_by_task(workspace: dict) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for dec in workspace["history"].get("decisions", []):
        if dec.get("state") in history.DECISION_STATES:
            result.setdefault(dec.get("task_id", ""), []).append(dec)
    for dec in workspace["current"].get("decisions", []):
        if dec.get("state") in history.DECISION_STATES:
            result.setdefault(dec.get("task_id", ""), []).append(dec)
    return result


def run_export(workspace: dict) -> dict:
    current = workspace["current"]
    exported = current.get("exported")
    if isinstance(exported, dict) and exported.get("snapshot_revision") == workspace.get("revision"):
        return {"workspace_changed": False, "result": copy.deepcopy(exported["result"])}

    pending = [d for d in current.get("decisions", []) if d.get("state") == "pending"]
    if pending:
        loc = "、".join(f"{d.get('id')}（{d.get('task_id')}）" for d in pending)
        raise AppError(
            "UNRESOLVED_DECISIONS",
            f"还有未处理的建议：{loc}。请全部确认、修改后确认、否决或暂缓后再导出。",
            409,
        )
    if not workspace.get("chat") or not workspace["chat"].get("records"):
        raise AppError("MISSING_INPUT", "还没有载入聊天文件，不能导出。请先上传本批聊天并完成分析。", 400)
    if not current.get("analysis_attempted") or not isinstance(current.get("analysis"), dict):
        raise AppError("ANALYSIS_REQUIRED", "本批聊天还没有分析。请先点击「开始分析」，再导出。", 409)

    new_records, _seen_dup, changed_ids = record_status(workspace)
    if changed_ids:
        raise AppError(
            "RECORD_CHANGED_NEEDS_REVIEW",
            f"以下聊天编号与已处理记录不同：{'、'.join(changed_ids)}，不能直接导出。请先核对原始记录。",
            409,
        )
    if new_records:
        analyzed = set(current.get("analyzed_ids", []))
        missing = [rec.get("编号") for rec in new_records if rec.get("编号") not in analyzed]
        if missing:
            raise AppError(
                "ANALYSIS_REQUIRED",
                f"以下新增记录还没有分析：{'、'.join(str(x) for x in missing)}。请先点击「开始分析」。",
                409,
            )

    # 记录已处理指纹（导出或继续时写固，重复导入不再调用模型）
    seen = workspace["history"]["seen"]
    for rec in workspace["chat"].get("records", []):
        history.seen_add(seen, rec.get("编号", ""), history.message_fingerprint(rec))

    effective = effective_tasks(workspace)
    if not effective:
        raise AppError("MISSING_INPUT", "任务表为空，无法导出。", 400)
    decisions_by_task = _combine_by_task(workspace)

    all_decisions = workspace["history"].get("decisions", []) + current.get("decisions", [])
    all_items = workspace["history"].get("items", []) + current.get("items", [])
    actions_all = all_actions(workspace)
    corrections_all = all_deferred_corrections(workspace)

    open_quote_ids: list[str] = []
    for dec in all_decisions:
        if is_active_deferred(dec):
            for eid in dec.get("evidence_ids", []):
                if eid not in open_quote_ids:
                    open_quote_ids.append(eid)
    for item in all_items:
        if not is_open_item(item):
            continue
        for eid in item.get("evidence_ids", []):
            if eid not in open_quote_ids:
                open_quote_ids.append(eid)
    for action in actions_all:
        if not is_open_action(action):
            continue
        for eid in action.get("evidence_ids", []):
            if eid not in open_quote_ids:
                open_quote_ids.append(eid)
    for corr in corrections_all:
        old_key = corr.get("record_id")
        new_key = corr.get("evidence_key")
        if old_key and old_key not in open_quote_ids:
            open_quote_ids.append(old_key)
        if new_key and new_key not in open_quote_ids:
            open_quote_ids.append(new_key)

    lookup = quote_lookup(workspace)
    sheet_quotes = {eid: copy.deepcopy(lookup[eid]) for eid in open_quote_ids if eid in lookup}
    sheet = {
        "scope": "sheet",
        "task_ids": [t["编号"] for t in effective],
        "seen": copy.deepcopy(seen),
        "items": [_serialize_item(i) for i in all_items],
        "actions": [_serialize_action(a) for a in actions_all],
        "corrections": [_serialize_deferred_correction(c) for c in corrections_all],
        "regroup_records": [
            _serialize_regroup_record(r)
            for r in workspace["history"].get("regroup_records", []) + current.get("regroup_records", [])
        ],
        "risks": [
            _serialize_risk(r)
            for r in workspace["history"].get("risks", []) + current.get("risks", [])
        ],
        "unchanged": [
            {
                "task_id": u.get("task_id", ""),
                "reason": u.get("reason", ""),
                "evidence_ids": list(u.get("evidence_ids", [])),
            }
            for u in workspace["history"].get("unchanged", []) + current.get("unchanged", [])
        ],
        "quotes": sheet_quotes,
    }

    carrier_id = min(t["编号"] for t in effective)
    exported_at = now_iso()
    new_revision = workspace["revision"] + 1
    csv_content = render_task_table_csv(effective, decisions_by_task, sheet, carrier_id)
    md_content = render_change_note(workspace, effective, lookup, exported_at, workspace["batch_id"])

    counts_current = {"confirmed": 0, "modified": 0, "rejected": 0, "deferred": 0}
    for dec in current.get("decisions", []):
        state = dec.get("state")
        if state in counts_current:
            counts_current[state] += 1
    total_changes = sum(
        len(dec.get("changes", []))
        for dec in current.get("decisions", [])
        if dec.get("state") in ("confirmed", "modified")
    )

    files = {
        "task_table": {
            "filename": f"有据任务核对表-{workspace['batch_id']}-r{new_revision}.csv",
            "media_type": "text/csv; charset=utf-8",
            "encoding": "utf-8-sig",
            "content": csv_content,
        },
        "change_note": {
            "filename": f"变更说明-{workspace['batch_id']}-r{new_revision}.md",
            "media_type": "text/markdown; charset=utf-8",
            "encoding": "utf-8",
            "content": md_content,
        },
    }
    result = {
        "workspace_id": workspace["workspace_id"],
        "batch_id": workspace["batch_id"],
        "revision": new_revision,
        "snapshot_revision": new_revision,
        "exported_at": exported_at,
        "files": files,
        "counts": {
            **counts_current,
            "pending": 0,
            "task_count": len(effective),
            "changed_fields": total_changes,
            "items": len(sheet["items"]),
            "actions_open": sum(1 for a in actions_all if is_open_action(a)),
            "deferred_corrections": len(sheet["corrections"]),
            "risks": len(sheet["risks"]),
            "unchanged": len(sheet["unchanged"]),
        },
    }

    workspace["revision"] = new_revision
    workspace["updated_at"] = exported_at
    current["exported"] = {
        "snapshot_revision": new_revision,
        "exported_at": exported_at,
        "result": result,
    }
    return {"workspace_changed": True, "result": result}


def continue_workspace(workspace: dict) -> dict:
    current = workspace["current"]
    pending = [d for d in current.get("decisions", []) if d.get("state") == "pending"]
    if pending:
        loc = "、".join(f"{d.get('id')}（{d.get('task_id')}）" for d in pending)
        raise AppError(
            "UNRESOLVED_DECISIONS",
            f"还有未处理的建议：{loc}。请全部处置后再继续下一批。",
            409,
        )
    exported = current.get("exported")
    if not isinstance(exported, dict) or exported.get("snapshot_revision") != workspace.get("revision"):
        raise AppError(
            "EXPORT_REQUIRED",
            "请先导出当前任务表和变更说明（保存到本地），再进入下一批。",
            409,
        )

    lookup = quote_lookup(workspace)
    new_tasks = effective_tasks(workspace)
    hist = workspace["history"]
    snapshot = batch_snapshot(workspace)
    workspace.setdefault("metrics", {"analysis_runs": [], "batches": [], "effort": []}).setdefault(
        "batches", []
    ).append(snapshot)

    for dec in current.get("decisions", []):
        item = copy.deepcopy(dec)
        item["origin"] = "history"
        hist["decisions"].append(item)
    for key in ("items", "risks", "unchanged", "actions"):
        for entry in current.get(key, []):
            item = copy.deepcopy(entry)
            item["origin"] = "history"
            hist.setdefault(key, []).append(item)
    for corr in current.get("deferred_corrections", []):
        if not any(
            isinstance(existing, dict) and existing.get("evidence_key") == corr.get("evidence_key")
            for existing in hist.get("deferred_corrections", [])
        ):
            item = copy.deepcopy(corr)
            item["origin"] = "history"
            hist.setdefault("deferred_corrections", []).append(item)
    for rec in current.get("regroup_records", []):
        item = copy.deepcopy(rec)
        item["origin"] = "history"
        hist.setdefault("regroup_records", []).append(item)

    # 只保留仍被未结事项（暂缓决定 + 全表事项 + 未收起跟进动作 + 暂缓更正）引用的原话
    open_ids: list[str] = []
    for dec in hist.get("decisions", []):
        if is_active_deferred(dec):
            for eid in dec.get("evidence_ids", []):
                if eid not in open_ids:
                    open_ids.append(eid)
    for item in hist.get("items", []):
        if not is_open_item(item):
            continue
        for eid in item.get("evidence_ids", []):
            if eid not in open_ids:
                open_ids.append(eid)
    for action in hist.get("actions", []):
        if not is_open_action(action):
            continue
        for eid in action.get("evidence_ids", []):
            if eid not in open_ids:
                open_ids.append(eid)
    for corr in hist.get("deferred_corrections", []):
        for key in ("record_id", "evidence_key"):
            val = corr.get(key)
            if val and val not in open_ids:
                open_ids.append(val)
    hist["quotes"] = {eid: copy.deepcopy(lookup[eid]) for eid in open_ids if eid in lookup}

    workspace["task_table"]["tasks"] = new_tasks
    workspace["task_table"]["has_history"] = True
    # The next upload uses the exported snapshot, not the original six-column import.
    workspace["warnings"] = [t for t in workspace.get("warnings", []) if not t.startswith("任务表只有六列")]
    workspace.pop("practice", None)
    workspace["chat"] = None
    workspace["current"] = {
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
        "evidence_keys": {},
    }
    workspace["batch_seq"] = int(workspace.get("batch_seq", 1)) + 1
    workspace["batch_id"] = f"{workspace['workspace_id']}-b{workspace['batch_seq']}"
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return {"workspace_changed": True}
