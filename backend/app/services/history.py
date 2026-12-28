from __future__ import annotations

import hashlib
import json
from typing import Any

from app.core.errors import AppError

TASK_FIELDS = ["编号", "工作项", "责任人", "当前安排", "截止日", "验收条件"]
CHANGEABLE_FIELDS = ["责任人", "当前安排", "截止日", "验收条件"]
CHAT_FIELDS = ["编号", "时间", "来源", "内容"]
HISTORY_COLUMN = "核对记录"
DECISION_STATES = ("confirmed", "modified", "rejected", "deferred")


def normalize_newlines(value: Any) -> str:
    return str(value if value is not None else "").replace("\r\n", "\n").replace("\r", "\n")


def message_fingerprint(record: dict) -> str:
    """方案 4.7：有序数组「编号、时间、来源、内容」→ 换行归一 LF → 紧凑 JSON UTF-8 → SHA-256。"""
    normalized = [normalize_newlines(record.get(field, "")) for field in CHAT_FIELDS]
    raw = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def seen_fingerprints(seen: dict, msg_id: str) -> list[str]:
    value = seen.get(msg_id) if isinstance(seen, dict) else None
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def seen_has(seen: dict, msg_id: str, fingerprint: str) -> bool:
    return fingerprint in seen_fingerprints(seen, msg_id)


def seen_add(seen: dict, msg_id: str, fingerprint: str) -> None:
    fps = seen_fingerprints(seen, msg_id)
    if fingerprint in fps:
        return
    fps.append(fingerprint)
    seen[msg_id] = fps[0] if len(fps) == 1 else fps


def empty_history() -> dict:
    return {
        "decisions": [],
        "items": [],
        "risks": [],
        "unchanged": [],
        "actions": [],
        "deferred_corrections": [],
        "regroup_records": [],
        "quotes": {},
        "seen": {},
    }


def _invalid_history(filename: str, row_no: int, reason: str) -> AppError:
    return AppError(
        "INVALID_HISTORY_RECORD",
        f"文件「{filename}」第 {row_no} 行「核对记录」无法读取：{reason}。已拒绝本次导入，未改动已加载数据。",
    )


def _validate_history_decision(raw: Any, task_id: str, filename: str, row_no: int) -> dict:
    if not isinstance(raw, dict):
        raise _invalid_history(filename, row_no, "决定条目不是对象")
    did = raw.get("id")
    if not isinstance(did, str) or not did.strip():
        raise _invalid_history(filename, row_no, "决定缺少编号")
    state = raw.get("state")
    if state not in DECISION_STATES:
        raise _invalid_history(filename, row_no, f"决定 {did} 的状态「{state}」不合法")
    summary = raw.get("summary")
    if not isinstance(summary, str):
        raise _invalid_history(filename, row_no, f"决定 {did} 缺少摘要")
    evidence_ids = raw.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not all(isinstance(x, str) for x in evidence_ids):
        raise _invalid_history(filename, row_no, f"决定 {did} 的依据编号格式不对")
    changes_raw = raw.get("changes")
    if not isinstance(changes_raw, list):
        raise _invalid_history(filename, row_no, f"决定 {did} 缺少字段变化列表")
    changes = []
    for ch in changes_raw:
        if not isinstance(ch, dict):
            raise _invalid_history(filename, row_no, f"决定 {did} 的字段变化不是对象")
        field = ch.get("field")
        if field not in CHANGEABLE_FIELDS:
            raise _invalid_history(filename, row_no, f"决定 {did} 含不可修改字段「{field}」")
        item = {"field": field}
        for key in ("before", "proposed", "after"):
            val = ch.get(key)
            if not isinstance(val, str):
                raise _invalid_history(filename, row_no, f"决定 {did} 的字段「{field}」缺少 {key}")
            item[key] = val
        if isinstance(ch.get("edited"), dict):
            item["edited"] = {str(k): str(v) for k, v in ch["edited"].items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(ch.get("evidence_ids"), list) and all(isinstance(x, str) for x in ch["evidence_ids"]):
            item["evidence_ids"] = list(ch["evidence_ids"])
        changes.append(item)
    reason = raw.get("reason", "")
    if not isinstance(reason, str):
        raise _invalid_history(filename, row_no, f"决定 {did} 的理由格式不对")
    out = {
        "id": did.strip(),
        "task_id": task_id,
        "state": state,
        "summary": summary,
        "evidence_ids": list(dict.fromkeys(evidence_ids)),
        "changes": changes,
        "reason": reason,
    }
    for key in (
        "ai_reason",
        "related_decision_id",
        "resolved_by",
        "final_summary",
        "adjustment_reason",
        "split_from",
        "unlinked_reminder_id",
        "unlinked_reason",
        "user_reason",
    ):
        if isinstance(raw.get(key), str) and raw[key]:
            out[key] = raw[key]
    if isinstance(raw.get("resolved_reminders"), list):
        ids = [x for x in raw["resolved_reminders"] if isinstance(x, str) and x]
        if ids:
            out["resolved_reminders"] = list(dict.fromkeys(ids))
    if isinstance(raw.get("reason_history"), list):
        reasons = [x for x in raw["reason_history"] if isinstance(x, str) and x.strip()]
        if reasons:
            out["reason_history"] = reasons
    if isinstance(raw.get("regroup_from"), list):
        ids = [x for x in raw["regroup_from"] if isinstance(x, str) and x.strip()]
        if ids:
            out["regroup_from"] = list(dict.fromkeys(ids))
    if isinstance(raw.get("regroup_reason"), str) and raw["regroup_reason"]:
        out["regroup_reason"] = raw["regroup_reason"]
    if isinstance(raw.get("relationship_reason"), str) and raw["relationship_reason"]:
        out["relationship_reason"] = raw["relationship_reason"]
    if isinstance(raw.get("relationship_history"), list):
        history_items = []
        for entry in raw["relationship_history"]:
            if not isinstance(entry, dict):
                continue
            norm: dict[str, Any] = {}
            if isinstance(entry.get("at"), str):
                norm["at"] = entry["at"]
            if isinstance(entry.get("action"), str) and entry["action"]:
                norm["action"] = entry["action"]
            for key in ("from_related_decision_id", "to_related_decision_id"):
                if isinstance(entry.get(key), str) and entry[key]:
                    norm[key] = entry[key]
                elif entry.get(key) is None and key in entry:
                    norm[key] = None
            if isinstance(entry.get("reason"), str):
                norm["reason"] = entry["reason"]
            if isinstance(entry.get("removed_evidence_ids"), list):
                ids = [x for x in entry["removed_evidence_ids"] if isinstance(x, str) and x]
                if ids:
                    norm["removed_evidence_ids"] = list(dict.fromkeys(ids))
            if norm:
                history_items.append(norm)
        if history_items:
            out["relationship_history"] = history_items
    if isinstance(raw.get("edited"), dict):
        out["edited"] = {str(k): str(v) for k, v in raw["edited"].items() if isinstance(k, str) and isinstance(v, str)}
    if isinstance(raw.get("uncertain_points"), list):
        pts = [x for x in raw["uncertain_points"] if isinstance(x, str) and x.strip()]
        if pts:
            out["uncertain_points"] = pts
    if raw.get("acceptance_claim"):
        out["acceptance_claim"] = True
    if raw.get("requires_acceptance_confirmation"):
        out["requires_acceptance_confirmation"] = True
    return out


def _validate_history_quote(raw: Any, filename: str, row_no: int, key: str) -> dict:
    if not isinstance(raw, dict):
        raise _invalid_history(filename, row_no, f"原文索引 {key} 不是对象")
    out = {}
    for field in ("time", "source", "content"):
        val = raw.get(field)
        if not isinstance(val, str):
            raise _invalid_history(filename, row_no, f"原文索引 {key} 缺少 {field}")
        out[field] = val
    if isinstance(raw.get("batch"), str) and raw["batch"].strip():
        out["batch"] = raw["batch"].strip()
    return out


def _validate_sheet(sheet: Any, task_ids: list[str], filename: str, row_no: int) -> dict:
    if not isinstance(sheet, dict) or sheet.get("scope") != "sheet":
        raise _invalid_history(filename, row_no, "全表对象不是 sheet 结构")
    sheet_task_ids = sheet.get("task_ids")
    if not isinstance(sheet_task_ids, list) or not all(isinstance(x, str) for x in sheet_task_ids):
        raise _invalid_history(filename, row_no, "全表对象缺少 task_ids")
    if len(set(sheet_task_ids)) != len(sheet_task_ids) or set(sheet_task_ids) != set(task_ids):
        raise AppError(
            "SHEET_TASK_IDS_MISMATCH",
            f"文件「{filename}」的全表对象 task_ids 与任务表编号集合不一致，无法有损续接。已拒绝本次导入，未改动已加载数据。",
        )
    seen_raw = sheet.get("seen", {})
    if not isinstance(seen_raw, dict):
        raise _invalid_history(filename, row_no, "全表对象 seen 不是对象")
    seen: dict[str, Any] = {}
    for key, val in seen_raw.items():
        if not isinstance(key, str):
            raise _invalid_history(filename, row_no, "全表对象 seen 含非字符串编号")
        if isinstance(val, str):
            seen[key] = val
        elif isinstance(val, list) and all(isinstance(x, str) for x in val):
            seen[key] = list(val)
        else:
            raise _invalid_history(filename, row_no, f"全表对象 seen[{key}] 指纹格式不对")

    items_raw = sheet.get("items", [])
    if not isinstance(items_raw, list):
        raise _invalid_history(filename, row_no, "全表对象 items 不是列表")
    items = []
    item_ids = set()
    for it in items_raw:
        if not isinstance(it, dict):
            raise _invalid_history(filename, row_no, "全表对象 items 含非对象条目")
        iid = it.get("id")
        kind = it.get("kind")
        summary = it.get("summary")
        ev = it.get("evidence_ids")
        if not isinstance(iid, str) or not iid.strip():
            raise _invalid_history(filename, row_no, "全表事项缺少编号")
        if iid in item_ids:
            raise _invalid_history(filename, row_no, f"全表事项编号重复：{iid}")
        item_ids.add(iid)
        if kind not in ("to_create", "to_verify"):
            raise _invalid_history(filename, row_no, f"全表事项 {iid} 类型不合法")
        if not isinstance(summary, str):
            raise _invalid_history(filename, row_no, f"全表事项 {iid} 缺少摘要")
        if not isinstance(ev, list) or not all(isinstance(x, str) for x in ev):
            raise _invalid_history(filename, row_no, f"全表事项 {iid} 的依据编号格式不对")
        normalized: dict[str, Any] = {
            "id": iid.strip(),
            "kind": kind,
            "summary": summary,
            "evidence_ids": list(dict.fromkeys(ev)),
            "state": "closed" if it.get("state") == "closed" else "open",
        }
        for key in ("owner", "due", "reason"):
            if isinstance(it.get(key), str) and it[key]:
                normalized[key] = it[key]
        if isinstance(it.get("questions"), list):
            normalized["questions"] = [x for x in it["questions"] if isinstance(x, str)]
        if kind == "to_create":
            normalized.setdefault("owner", "未定")
            normalized.setdefault("due", "未定")
        elif kind == "to_verify":
            normalized.setdefault("questions", ["请补充能判断归属的具体信息"])
        if normalized["state"] == "closed":
            if isinstance(it.get("resolution"), str) and it["resolution"].strip():
                normalized["resolution"] = it["resolution"]
            if isinstance(it.get("resolution_evidence_ids"), list):
                rev_ids = [x for x in it["resolution_evidence_ids"] if isinstance(x, str) and x]
                if rev_ids:
                    normalized["resolution_evidence_ids"] = list(dict.fromkeys(rev_ids))
            if isinstance(it.get("closed_revision"), int):
                normalized["closed_revision"] = it["closed_revision"]
        items.append(normalized)

    quotes_raw = sheet.get("quotes", {})
    if not isinstance(quotes_raw, dict):
        raise _invalid_history(filename, row_no, "全表对象 quotes 不是对象")
    quotes = {}
    for key, val in quotes_raw.items():
        if not isinstance(key, str):
            raise _invalid_history(filename, row_no, "原文索引编号不合法")
        quotes[key] = _validate_history_quote(val, filename, row_no, key)

    risks_raw = sheet.get("risks", [])
    if not isinstance(risks_raw, list):
        raise _invalid_history(filename, row_no, "全表对象 risks 不是列表")
    risks = []
    for r in risks_raw:
        if not isinstance(r, dict):
            raise _invalid_history(filename, row_no, "风险条目不是对象")
        rid = r.get("id") if isinstance(r.get("id"), str) and r.get("id").strip() else None
        task_id = r.get("task_id")
        summary = r.get("summary")
        ev = r.get("evidence_ids")
        if not isinstance(task_id, str) or not task_id:
            raise _invalid_history(filename, row_no, "风险条目缺少任务编号")
        if not isinstance(summary, str):
            raise _invalid_history(filename, row_no, "风险条目缺少摘要")
        if not isinstance(ev, list) or not all(isinstance(x, str) for x in ev):
            raise _invalid_history(filename, row_no, "风险条目的依据编号格式不对")
        item = {"id": rid, "task_id": task_id, "summary": summary, "evidence_ids": list(dict.fromkeys(ev))}
        if isinstance(r.get("next_action"), str):
            item["next_action"] = r["next_action"]
        risks.append(item)

    unchanged_raw = sheet.get("unchanged", [])
    if not isinstance(unchanged_raw, list):
        raise _invalid_history(filename, row_no, "全表对象 unchanged 不是列表")
    unchanged = []
    for u in unchanged_raw:
        if not isinstance(u, dict):
            raise _invalid_history(filename, row_no, "保持原样条目不是对象")
        task_id = u.get("task_id")
        reason = u.get("reason")
        ev = u.get("evidence_ids")
        if not isinstance(task_id, str) or not task_id:
            raise _invalid_history(filename, row_no, "保持原样条目缺少任务编号")
        if not isinstance(reason, str):
            raise _invalid_history(filename, row_no, "保持原样条目缺少原因")
        if not isinstance(ev, list) or not all(isinstance(x, str) for x in ev):
            raise _invalid_history(filename, row_no, "保持原样条目的依据编号格式不对")
        unchanged.append({"task_id": task_id, "reason": reason, "evidence_ids": list(dict.fromkeys(ev))})

    actions_raw = sheet.get("actions", [])
    if not isinstance(actions_raw, list):
        raise _invalid_history(filename, row_no, "全表对象 actions 不是列表")
    actions = []
    action_ids = set()
    for act in actions_raw:
        if not isinstance(act, dict):
            raise _invalid_history(filename, row_no, "全表对象 actions 含非对象条目")
        aid = act.get("id")
        summary = act.get("summary")
        ev = act.get("evidence_ids")
        if not isinstance(aid, str) or not aid.strip():
            raise _invalid_history(filename, row_no, "跟进动作缺少编号")
        if aid in action_ids:
            raise _invalid_history(filename, row_no, f"跟进动作编号重复：{aid}")
        action_ids.add(aid)
        if not isinstance(summary, str):
            raise _invalid_history(filename, row_no, f"跟进动作 {aid} 缺少摘要")
        if not isinstance(ev, list) or not all(isinstance(x, str) for x in ev):
            raise _invalid_history(filename, row_no, f"跟进动作 {aid} 的依据编号格式不对")
        normalized_act: dict[str, Any] = {
            "id": aid.strip(),
            "summary": summary,
            "owner": act.get("owner") if isinstance(act.get("owner"), str) and act.get("owner") else "未定",
            "due": act.get("due") if isinstance(act.get("due"), str) and act.get("due") else "未定",
            "evidence_ids": list(dict.fromkeys(ev)),
            "state": "closed" if act.get("state") == "closed" else "open",
        }
        if isinstance(act.get("task_id"), str) and act["task_id"].strip():
            normalized_act["task_id"] = act["task_id"].strip()
        if isinstance(act.get("reason"), str) and act["reason"]:
            normalized_act["reason"] = act["reason"]
        if normalized_act["state"] == "closed":
            if isinstance(act.get("resolution"), str) and act["resolution"].strip():
                normalized_act["resolution"] = act["resolution"]
            if isinstance(act.get("resolution_evidence_ids"), list):
                rev_ids = [x for x in act["resolution_evidence_ids"] if isinstance(x, str) and x]
                if rev_ids:
                    normalized_act["resolution_evidence_ids"] = list(dict.fromkeys(rev_ids))
            if isinstance(act.get("closed_revision"), int):
                normalized_act["closed_revision"] = act["closed_revision"]
        actions.append(normalized_act)

    corrections_raw = sheet.get("corrections", [])
    if not isinstance(corrections_raw, list):
        raise _invalid_history(filename, row_no, "全表对象 corrections 不是列表")
    corrections: list[dict] = []
    corr_versions: set[tuple[str, str]] = set()
    corr_keys: set[str] = set()
    for corr in corrections_raw:
        if not isinstance(corr, dict):
            raise _invalid_history(filename, row_no, "全表对象 corrections 含非对象条目")
        record_id = corr.get("record_id")
        evidence_key = corr.get("evidence_key")
        reason = corr.get("reason")
        new_fp = corr.get("new_fingerprint")
        old_fps = corr.get("old_fingerprints")
        if not isinstance(record_id, str) or not record_id.strip():
            raise _invalid_history(filename, row_no, "暂缓更正缺少 record_id")
        if not isinstance(evidence_key, str) or not evidence_key.strip():
            raise _invalid_history(filename, row_no, f"暂缓更正 {record_id} 缺少 evidence_key")
        if not isinstance(reason, str) or not reason.strip():
            raise _invalid_history(filename, row_no, f"暂缓更正 {record_id} 缺少暂缓原因")
        if not isinstance(new_fp, str) or not new_fp:
            raise _invalid_history(filename, row_no, f"暂缓更正 {record_id} 缺新指纹")
        version = (record_id.strip(), new_fp)
        if version in corr_versions or evidence_key.strip() in corr_keys:
            raise _invalid_history(filename, row_no, f"暂缓更正版本重复：{record_id}")
        corr_versions.add(version)
        corr_keys.add(evidence_key.strip())
        if not isinstance(old_fps, list) or not all(isinstance(x, str) for x in old_fps):
            raise _invalid_history(filename, row_no, f"暂缓更正 {record_id} 旧指纹格式不对")
        entry: dict[str, Any] = {
            "record_id": record_id.strip(),
            "evidence_key": evidence_key.strip(),
            "new_fingerprint": new_fp,
            "old_fingerprints": list(old_fps),
            "reason": reason.strip(),
            "state": "deferred",
        }
        if isinstance(corr.get("old_quote"), dict):
            entry["old_quote"] = _validate_history_quote(corr["old_quote"], filename, row_no, record_id)
        if isinstance(corr.get("batch_id"), str) and corr["batch_id"].strip():
            entry["batch_id"] = corr["batch_id"].strip()
        corrections.append(entry)

    regroup_raw = sheet.get("regroup_records", [])
    if not isinstance(regroup_raw, list):
        raise _invalid_history(filename, row_no, "全表对象 regroup_records 不是列表")
    regroup_records: list[dict] = []
    seen_regroup_ids: set[str] = set()
    for rec in regroup_raw:
        if not isinstance(rec, dict):
            raise _invalid_history(filename, row_no, "重新合组记录不是对象")
        rid = rec.get("id")
        if not isinstance(rid, str) or not rid.strip():
            raise _invalid_history(filename, row_no, "重新合组记录缺少编号")
        if rid in seen_regroup_ids:
            raise _invalid_history(filename, row_no, f"重新合组记录编号重复：{rid}")
        seen_regroup_ids.add(rid)
        replaced = rec.get("replaced_decision_ids")
        created = rec.get("decision_ids")
        if not isinstance(replaced, list) or not all(isinstance(x, str) for x in replaced):
            raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的 replaced_decision_ids 格式不对")
        if not isinstance(created, list) or not all(isinstance(x, str) for x in created):
            raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的 decision_ids 格式不对")
        normalized_rec: dict[str, Any] = {
            "id": rid.strip(),
            "replaced_decision_ids": list(replaced),
            "decision_ids": list(created),
        }
        for key in ("batch_id", "created_at", "reason"):
            if isinstance(rec.get(key), str) and rec[key]:
                normalized_rec[key] = rec[key]
        groups_raw = rec.get("groups", [])
        if not isinstance(groups_raw, list):
            raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的 groups 不是列表")
        groups = []
        for g in groups_raw:
            if not isinstance(g, dict):
                raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的 groups 含非对象")
            if not isinstance(g.get("fields", []), list) or not isinstance(g.get("evidence_ids", []), list):
                raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的分组字段/依据格式不对")
            item: dict[str, Any] = {
                "decision_id": g.get("decision_id", ""),
                "summary": g.get("summary", ""),
                "fields": [x for x in g.get("fields", []) if isinstance(x, str)],
                "evidence_ids": [x for x in g.get("evidence_ids", []) if isinstance(x, str)],
            }
            if not isinstance(item["decision_id"], str) or not isinstance(item["summary"], str):
                raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的分组格式不对")
            if isinstance(g.get("related_decision_id"), str) and g["related_decision_id"]:
                item["related_decision_id"] = g["related_decision_id"]
            groups.append(item)
        normalized_rec["groups"] = groups
        sources_raw = rec.get("source_decisions", [])
        if not isinstance(sources_raw, list):
            raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的 source_decisions 不是列表")
        sources = []
        for s in sources_raw:
            if not isinstance(s, dict):
                raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的 source_decisions 含非对象")
            src: dict[str, Any] = {
                "id": s.get("id", ""),
                "task_id": s.get("task_id", ""),
                "summary": s.get("summary", ""),
            }
            if not all(isinstance(src[k], str) for k in ("id", "task_id", "summary")):
                raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的来源决定格式不对")
            for key in ("reason", "ai_reason", "related_decision_id", "adjustment_reason", "regroup_reason"):
                if isinstance(s.get(key), str) and s[key]:
                    src[key] = s[key]
            if not isinstance(s.get("evidence_ids", []), list):
                raise _invalid_history(filename, row_no, f"重新合组记录 {rid} 的来源依据格式不对")
            src["evidence_ids"] = [x for x in s.get("evidence_ids", []) if isinstance(x, str)]
            sources.append(src)
        normalized_rec["source_decisions"] = sources
        regroup_records.append(normalized_rec)

    return {
        "sheet_task_ids": list(sheet_task_ids),
        "seen": seen,
        "items": items,
        "actions": actions,
        "corrections": corrections,
        "regroup_records": regroup_records,
        "quotes": quotes,
        "risks": risks,
        "unchanged": unchanged,
    }


def parse_history_rows(history_rows: list[tuple[int, str, str]], tasks: list[dict], filename: str) -> dict:
    """history_rows: [(行号, 编号, 第七列原始文本)]；任务表有第七列时每一行都必须有可读记录。"""
    task_ids = [t["编号"] for t in tasks]
    decisions: list[dict] = []
    decision_ids: set[str] = set()
    sheets: list[tuple[int, Any]] = []

    for row_no, task_id, raw_cell in history_rows:
        if not str(raw_cell).strip():
            raise _invalid_history(filename, row_no, "第七列为空（局部丢列）")
        try:
            obj = json.loads(raw_cell)
        except (TypeError, json.JSONDecodeError):
            raise _invalid_history(filename, row_no, "不是合法 JSON")
        if not isinstance(obj, dict):
            raise _invalid_history(filename, row_no, "不是 JSON 对象")
        if obj.get("v") != 1:
            raise _invalid_history(filename, row_no, f"版本号 v 应为 1（实际 {obj.get('v')!r}）")
        if obj.get("task_id") != task_id:
            raise _invalid_history(filename, row_no, f"task_id 与本行编号不一致（记录 {obj.get('task_id')!r}，本行 {task_id!r}）")
        decs = obj.get("decisions")
        if not isinstance(decs, list):
            raise _invalid_history(filename, row_no, "decisions 不是列表")
        for raw_dec in decs:
            dec = _validate_history_decision(raw_dec, task_id, filename, row_no)
            if dec["id"] in decision_ids:
                raise _invalid_history(filename, row_no, f"决定编号重复：{dec['id']}")
            decision_ids.add(dec["id"])
            decisions.append(dec)
        if "sheet" in obj and obj["sheet"] is not None:
            sheets.append((row_no, obj["sheet"]))

    if len(sheets) == 0:
        raise AppError(
            "SHEET_OBJECT_MISSING",
            f"文件「{filename}」的第七列缺少全表对象（sheet），无法安全续接。请使用未编辑的导出副本；若这是一份新的六列表，请去掉第七列后导入。",
        )
    if len(sheets) > 1:
        rows = "、".join(str(r) for r, _ in sheets)
        raise AppError(
            "MULTIPLE_SHEET_OBJECTS",
            f"文件「{filename}」出现了 {len(sheets)} 个全表对象（第 {rows} 行），只能有一个。已拒绝本次导入。",
        )
    sheet = _validate_sheet(sheets[0][1], task_ids, filename, sheets[0][0])
    return {
        "decisions": decisions,
        "items": sheet["items"],
        "actions": sheet["actions"],
        "deferred_corrections": sheet["corrections"],
        "regroup_records": sheet["regroup_records"],
        "risks": sheet["risks"],
        "unchanged": sheet["unchanged"],
        "quotes": sheet["quotes"],
        "seen": sheet["seen"],
    }


def empty_sheet(
    task_ids: list[str],
    seen: dict,
    items: list[dict],
    risks: list[dict],
    unchanged: list[dict],
    quotes: dict,
    actions: list[dict] | None = None,
    corrections: list[dict] | None = None,
    regroup_records: list[dict] | None = None,
) -> dict:
    sheet = {
        "scope": "sheet",
        "task_ids": list(task_ids),
        "seen": dict(seen),
        "items": list(items),
        "risks": list(risks),
        "unchanged": list(unchanged),
        "quotes": dict(quotes),
    }
    if actions:
        sheet["actions"] = list(actions)
    if corrections:
        sheet["corrections"] = list(corrections)
    if regroup_records:
        sheet["regroup_records"] = list(regroup_records)
    return sheet
