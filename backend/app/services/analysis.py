from __future__ import annotations

import json
import time
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path

from app.core.audit import now_iso
from app.core.config import Settings
from app.core.errors import AppError
from app.services import history, indexed_review, validation
from app.services.model_client import total_cost_if_known, valid_cost
from app.services.workspace import (
    all_actions,
    all_decisions,
    inspect_records,
    is_active_deferred,
    is_open_action,
    next_number,
)


def load_prompt(settings: Settings) -> str:
    path = Path(settings.prompt_dir) / f"review_{settings.prompt_version}.txt"
    if not path.is_file():
        raise AppError("PROMPT_NOT_FOUND", f"找不到提示词版本「{settings.prompt_version}」的文件。", 500)
    try:
        prompt = path.read_text(encoding="utf-8")
        if settings.compact_response:
            # 保留 v4 全部业务规则。轻量模式补充短输出约束，避免旧跟进编号被当成新证据。
            prompt += "\n" + path.with_name("compact_v1.txt").read_text(encoding="utf-8")
        return prompt
    except OSError:
        raise AppError("PROMPT_NOT_FOUND", f"提示词版本「{settings.prompt_version}」无法读取。", 500)


def _all_quotes(workspace: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for qid, quote in workspace.get("history", {}).get("quotes", {}).items():
        if isinstance(quote, dict):
            result[qid] = {
                "time": quote.get("time", ""),
                "source": quote.get("source", ""),
                "content": quote.get("content", ""),
            }
    # 已暂缓决定只能引用当时留存的原话。新记录（含同号更正）由 materials
    # 单独送入模型，不用尚未采纳的本批聊天补写、替换历史版本。
    return result


def build_analysis_payload(workspace: dict, materials: list[dict], settings: Settings) -> dict:
    tasks = workspace["task_table"]["tasks"]
    quotes = _all_quotes(workspace)

    related_deferred: list[dict] = []
    for dec in all_decisions(workspace):
        if not is_active_deferred(dec):
            continue
        blocks: dict[str, dict] = {}
        for eid in dec.get("evidence_ids", []):
            if eid in quotes:
                blocks[eid] = quotes[eid]
        related_deferred.append(
            {
                "decision_id": dec.get("id"),
                "task_id": dec.get("task_id"),
                "summary": dec.get("summary", ""),
                "evidence_ids": list(dec.get("evidence_ids", [])),
                "reason": dec.get("reason", ""),
                "reason_history": list(dec.get("reason_history", [])),
                "quotes": blocks,
            }
        )

    open_actions: list[dict] = []
    for action in all_actions(workspace):
        if not is_open_action(action):
            continue
        entry = {
            "action_id": action.get("id"),
            "task_id": action.get("task_id"),
            "summary": action.get("summary", ""),
            "owner": action.get("owner") or "未定",
            "due": action.get("due") or "未定",
            "evidence_ids": list(action.get("evidence_ids", [])),
        }
        if action.get("reason"):
            entry["reason"] = action["reason"]
        open_actions.append(entry)

    new_records = []
    for material in materials:
        rec = material["record"]
        entry = {field: rec.get(field, "") for field in history.CHAT_FIELDS}
        entry["evidence_key"] = material.get("evidence_key") or rec.get("编号", "")
        if material.get("is_correction"):
            entry["corrects_previous_version"] = True
            if material.get("old_quote"):
                entry["previous_quote"] = material["old_quote"]
        new_records.append(entry)

    return {
        "prompt_version": settings.prompt_version,
        "tasks": [{field: task.get(field, "") for field in history.TASK_FIELDS} for task in tasks],
        "new_records": new_records,
        "related_deferred": related_deferred,
        "open_actions": open_actions,
    }


def _sum_usage(usage: dict | None) -> tuple[int, int]:
    if not isinstance(usage, dict):
        return 0, 0
    inp = usage.get("input_tokens")
    out = usage.get("output_tokens")
    return (inp if type(inp) is int and inp >= 0 else 0), (out if type(out) is int and out >= 0 else 0)


def _append_run(workspace: dict, record: dict) -> None:
    metrics = workspace.setdefault("metrics", {"analysis_runs": [], "batches": [], "effort": []})
    metrics.setdefault("analysis_runs", [])
    seq = next_number(metrics["analysis_runs"], "AR")
    record["id"] = f"AR{seq}"
    metrics["analysis_runs"].append(record)


def _deferred_entry(item: dict, reason: str, batch_id: str) -> dict:
    return {
        "record_id": item["id"],
        "evidence_key": item["evidence_key"],
        "new_fingerprint": item["new_fingerprint"],
        "old_fingerprints": list(item.get("old_fingerprints", [])),
        "old_quote": deepcopy(item.get("old_quote")),
        "reason": reason.strip(),
        "state": "deferred",
        "batch_id": batch_id,
        "origin": "current",
    }


def run_analysis(
    workspace: dict,
    settings: Settings,
    model_client,
    prompt_version_req: str | None = None,
    confirm_corrections: list[str] | None = None,
    correction_decisions: list[dict] | None = None,
    progress: Callable[[str], None] | None = None,
    *, confirm_company_data: bool = False,
    authorize_model: Callable[[], None] | None = None,
) -> dict:
    if prompt_version_req is not None and prompt_version_req != settings.prompt_version:
        raise AppError(
            "PROMPT_VERSION_MISMATCH",
            f"请求的提示词版本「{prompt_version_req}」与当前服务配置「{settings.prompt_version}」不一致，请刷新后重试。",
            400,
        )
    if not workspace.get("task_table", {}).get("tasks"):
        raise AppError("MISSING_INPUT", "还没有载入任务表。", 400)
    chat = workspace.get("chat")
    if not chat or not chat.get("records"):
        raise AppError("MISSING_INPUT", "还没有载入聊天文件，无法分析。请先上传本批聊天 CSV。", 400)

    info = inspect_records(workspace)
    materials = list(info["materials"])
    changed = list(info["changed"])
    seen_dup = info["seen_duplicates"]
    current = workspace["current"]
    material_ids = [m["record"]["编号"] for m in materials]

    # 处置同号更正：每条必须明确选择“采用更正”或“暂缓更正”，不得静默跳过。
    correction_actions: dict[str, dict] = {}
    for cid in confirm_corrections or []:
        if cid in correction_actions:
            raise AppError("INVALID_CORRECTIONS", "更正处置重复，每条记录只能选择一次。未调用模型。", 400)
        if isinstance(cid, str) and cid:
            correction_actions[cid] = {"action": "adopt", "reason": ""}
    for raw in correction_decisions or []:
        if isinstance(raw, dict):
            rid = str(raw.get("record_id") or "").strip()
            action = raw.get("action")
            reason = str(raw.get("reason") or "").strip()
        else:
            rid = str(getattr(raw, "record_id", "") or "").strip()
            action = getattr(raw, "action", None)
            reason = str(getattr(raw, "reason", "") or "").strip()
        if not rid or action not in ("adopt", "defer"):
            raise AppError(
                "INVALID_CORRECTIONS",
                "同号更正的处置格式不对：每条需要 record_id 与 adopt/defer。已保留已加载内容，未调用模型。",
                400,
            )
        if rid in correction_actions:
            raise AppError(
                "INVALID_CORRECTIONS",
                f"记录 {rid} 的更正处置重复出现；请每条只选择一次「采用更正」或「暂缓更正」。未调用模型。",
                400,
            )
        correction_actions[rid] = {"action": action, "reason": reason}

    changed_ids = {c["id"] for c in changed}
    unknown_ids = [rid for rid in correction_actions if rid not in changed_ids]
    if unknown_ids:
        raise AppError(
            "INVALID_CORRECTIONS",
            f"以下编号不是当前待处理的同号更正：{'、'.join(unknown_ids)}。请刷新后重新核对；未调用模型。",
            400,
        )

    if changed:
        missing = [c["id"] for c in changed if c["id"] not in correction_actions]
        if missing:
            ids = "、".join(missing)
            raise AppError(
                "RECORD_CHANGED_NEEDS_REVIEW",
                f"以下聊天编号与已处理记录不同：{ids}。请逐条核对旧决定摘要、可用原话和新内容，"
                "为每条明确选择「采用更正」或「暂缓更正（填写原因）」后再分析；"
                "未处理的更正不会被当作重复记录静默跳过。已加载文件、已确认决定和草稿均保留。",
                409,
            )
        for item in changed:
            choice = correction_actions[item["id"]]
            if choice["action"] == "adopt":
                materials.append(
                    {
                        "record": item["new_record"],
                        "evidence_key": item["evidence_key"],
                        "is_correction": True,
                        "old_fingerprints": item["old_fingerprints"],
                        "old_quote": item["old_quote"],
                        "new_fingerprint": item["new_fingerprint"],
                    }
                )
            else:
                if not choice["reason"]:
                    raise AppError(
                        "CORRECTION_REASON_REQUIRED",
                        f"记录 {item['id']} 选择暂缓更正时必须填写原因，程序不会代你填写；"
                        "其他更正和已加载内容保持不变，未调用模型。",
                        400,
                    )
        material_ids = [m["record"]["编号"] for m in materials]

    deferred_entries = [
        _deferred_entry(item, correction_actions[item["id"]]["reason"], workspace["batch_id"])
        for item in changed
        if correction_actions.get(item["id"], {}).get("action") == "defer"
    ]

    # 重复点击「开始分析」：已有结果直接返回，不再调用模型
    if (
        isinstance(current.get("analysis"), dict)
        and set(material_ids) <= set(current.get("analyzed_ids", []))
        and not changed
    ):
        return {
            "workspace_changed": False,
            "skipped": True,
            "skip_reason": "cached_analysis",
            "new_record_count": len(materials),
            "duplicate_count": seen_dup,
            "proposals": None,
        }

    # 没有需要分析的新材料（全部重复，或更正已明确暂缓）
    if not materials:
        if deferred_entries:
            existing = {c.get("record_id") for c in current.get("deferred_corrections", []) if isinstance(c, dict)}
            for entry in deferred_entries:
                if entry["record_id"] not in existing:
                    current.setdefault("deferred_corrections", []).append(entry)
                    current.setdefault("evidence_keys", {})[entry["record_id"]] = entry["evidence_key"]
            current["analysis_attempted"] = True
            current["analysis"] = {
                "status": "skipped",
                "model": settings.model,
                "prompt_version": settings.prompt_version,
                "calls": 0,
                "retries": 0,
                "duration_ms": 0,
                "input_tokens": None,
                "output_tokens": None,
                "new_record_count": 0,
                "duplicate_count": seen_dup,
                "skipped_reason": "corrections_deferred",
                "request_ids": [],
                "auto_items_added": 0,
            }
            current["exported"] = None
            workspace["revision"] += 1
            workspace["updated_at"] = now_iso()
            return {
                "workspace_changed": True,
                "skipped": True,
                "skip_reason": "corrections_deferred",
                "new_record_count": 0,
                "duplicate_count": seen_dup,
                "proposals": None,
            }
        changed_ws = False
        if not current.get("analysis_attempted") or not isinstance(current.get("analysis"), dict):
            current["analysis_attempted"] = True
            current["analysis"] = {
                "status": "skipped",
                "model": settings.model,
                "prompt_version": settings.prompt_version,
                "calls": 0,
                "retries": 0,
                "duration_ms": 0,
                "input_tokens": None,
                "output_tokens": None,
                "new_record_count": 0,
                "duplicate_count": seen_dup,
                "skipped_reason": "no_new_records",
                "request_ids": [],
                "auto_items_added": 0,
            }
            workspace["revision"] += 1
            workspace["updated_at"] = now_iso()
            changed_ws = True
        return {
            "workspace_changed": changed_ws,
            "skipped": True,
            "skip_reason": "no_new_records",
            "new_record_count": 0,
            "duplicate_count": seen_dup,
            "proposals": None,
        }

    # Cached results, duplicates and all-deferred corrections above are local operations.
    if authorize_model:
        authorize_model()
    if workspace.get("company_sources") and not confirm_company_data:
        raise AppError("COMPANY_CONSENT", "请确认这批企业资料获准交给当前配置的模型核对。", 403)
    prompt = load_prompt(settings)
    payload = build_analysis_payload(workspace, materials, settings)
    separators = (",", ":") if settings.compact_response else None
    full_messages: list[dict] = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=separators)},
    ]
    indexed = None
    if getattr(model_client, "supports_indexed_review", False):
        indexed = indexed_review.prepare(payload, settings)
    messages = indexed or full_messages

    max_calls = max(1, min(int(settings.max_model_calls), 2))
    calls = 0
    total_input = 0
    total_output = 0
    reasoning_counts: list[int] = []
    total_duration = 0
    request_ids: list[str] = []
    call_costs: list[float | None] = []
    last_error: str | None = None
    proposals: dict | None = None
    start = time.monotonic()
    wall_ms = 0

    try:
        while calls < max_calls:
            calls += 1
            if progress:
                progress("comparing" if calls == 1 else "retrying")
            try:
                if authorize_model:
                    authorize_model()
                result = model_client.complete(messages)
            except AppError:
                raise
            except Exception as exc:
                raise AppError(
                    "MODEL_ERROR",
                    "模型服务调用失败，请稍后重试。已保留上传内容和已确认的决定。",
                    502,
                ) from exc
            duration = getattr(result, "duration_ms", 0)
            if isinstance(duration, (int, float)):
                total_duration += int(duration)
            req_id = getattr(result, "request_id", None)
            if isinstance(req_id, str) and req_id:
                request_ids.append(req_id)
            usage = getattr(result, "usage", None)
            inp, out = _sum_usage(usage)
            reasoning = usage.get("reasoning_tokens") if isinstance(usage, dict) else None
            if type(reasoning) is int and 0 <= reasoning <= out:
                reasoning_counts.append(reasoning)
            total_input += inp
            total_output += out
            cost = getattr(result, "cost", None)
            call_costs.append(valid_cost(cost))
            if progress:
                progress("validating")
            content = getattr(result, "content", "")
            try:
                if indexed and calls == 1:
                    parsed = indexed_review.decode(content, payload, workspace.get("history"))
                else:
                    parsed = validation.parse_model_response(content)
                proposals = validation.validate_proposals(parsed, workspace, materials)
                last_error = None
                break
            except validation.ProposalValidationError as exc:
                last_error = str(exc)
                if calls < max_calls:
                    if indexed:
                        # 仅结构或业务校验未通过时，使用原有的那一次重试。
                        # 不让不合规标签影响完整核对，不拼接首轮的部分结果。
                        messages = full_messages
                        continue
                    previous = content[:4000] if isinstance(content, str) else ""
                    messages = messages + [
                        {"role": "assistant", "content": previous},
                        {
                            "role": "user",
                            "content": (
                                f"上一次返回没有通过校验：{last_error}。"
                                "请只返回修正后的完整 JSON 对象，字段名严格使用中文原名（责任人/当前安排/截止日/验收条件），"
                                "不要输出 Markdown 或解释。"
                            ),
                        },
                    ]
                    continue
                raise AppError(
                    "MODEL_OUTPUT_INVALID",
                    f"模型返回的建议未通过校验：{last_error}。"
                    "本次未改动任务表和已确认决定，已保留上传内容与草稿；请稍后重试或按提示调整后继续。",
                    502,
                )

        if proposals is None:
            raise AppError(
                "MODEL_OUTPUT_INVALID",
                f"模型返回的建议未通过校验：{last_error or '未知原因'}。"
                "本次未改动任务表和已确认决定，已保留上传内容与草稿；请稍后重试或按提示调整后继续。",
                502,
            )
        wall_ms = int((time.monotonic() - start) * 1000)
    except AppError as exc:
        wall_ms = int((time.monotonic() - start) * 1000)
        total_cost = total_cost_if_known(call_costs)
        _append_run(
            workspace,
            {
                "batch_id": workspace.get("batch_id"),
                "batch_seq": int(workspace.get("batch_seq", 1)),
                "timestamp": now_iso(),
                "status": "failed",
                "model": settings.model,
                "prompt_version": settings.prompt_version,
                "calls": calls,
                "retries": max(0, calls - 1),
                "duration_ms": wall_ms,
                "input_tokens": total_input if (total_input or total_output) else None,
                "output_tokens": total_output if (total_input or total_output) else None,
                "cost": total_cost,
                "request_ids": request_ids,
                "error_code": exc.code,
                "new_record_count": len(materials),
                "duplicate_count": seen_dup,
            },
        )
        raise

    total_cost = total_cost_if_known(call_costs)

    current["decisions"].extend(proposals["decisions"])
    current["risks"].extend(proposals["risks"])
    current["items"].extend(proposals["items"])
    current["unchanged"].extend(proposals["unchanged"])
    current.setdefault("actions", []).extend(proposals.get("actions", []))
    current.setdefault("action_suggestions", []).extend(proposals.get("action_suggestions", []))
    current["analyzed_ids"] = list(dict.fromkeys(list(current.get("analyzed_ids", [])) + material_ids))
    evidence_keys = dict(current.get("evidence_keys", {}))
    for material in materials:
        evidence_keys[material["record"]["编号"]] = material["evidence_key"]
    for entry in deferred_entries:
        evidence_keys[entry["record_id"]] = entry["evidence_key"]
    current["evidence_keys"] = evidence_keys
    corrections = {c.get("id"): c for c in current.get("corrections", []) if isinstance(c, dict) and c.get("id")}
    for item in changed:
        if correction_actions.get(item["id"], {}).get("action") != "adopt":
            continue
        corrections[item["id"]] = {
            "id": item["id"],
            "evidence_key": item["evidence_key"],
            "new_fingerprint": item["new_fingerprint"],
            "old_fingerprints": item["old_fingerprints"],
            "old_quote": item["old_quote"],
        }
    if corrections:
        current["corrections"] = list(corrections.values())
    if deferred_entries:
        existing = {c.get("record_id") for c in current.get("deferred_corrections", []) if isinstance(c, dict)}
        for entry in deferred_entries:
            if entry["record_id"] not in existing:
                current.setdefault("deferred_corrections", []).append(entry)
    current["analysis_attempted"] = True
    current["analysis"] = {
        "status": "completed",
        "model": settings.model,
        "prompt_version": settings.prompt_version,
        "calls": calls,
        "retries": calls - 1,
        "duration_ms": total_duration,
        "review_mode": ("indexed" if calls == 1 else "full_retry") if indexed else "full",
        "requested_reasoning_effort": settings.reasoning_effort,
        "reasoning_tokens": sum(reasoning_counts) if len(reasoning_counts) == calls else None,
        "input_tokens": total_input if (total_input or total_output) else None,
        "output_tokens": total_output if (total_input or total_output) else None,
        "cost": total_cost,
        "new_record_count": len(materials),
        "duplicate_count": seen_dup,
        "request_ids": request_ids,
        "auto_items_added": proposals.get("auto_items", 0),
    }
    current["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    _append_run(
        workspace,
        {
            "batch_id": workspace.get("batch_id"),
            "batch_seq": int(workspace.get("batch_seq", 1)),
            "timestamp": now_iso(),
            "status": "success",
            "model": settings.model,
            "prompt_version": settings.prompt_version,
            "calls": calls,
            "retries": calls - 1,
            "duration_ms": wall_ms if wall_ms > 0 else total_duration,
            "input_tokens": total_input if (total_input or total_output) else None,
            "output_tokens": total_output if (total_input or total_output) else None,
            "cost": total_cost,
            "request_ids": request_ids,
            "error_code": None,
            "new_record_count": len(materials),
            "duplicate_count": seen_dup,
        },
    )

    return {
        "workspace_changed": True,
        "skipped": False,
        "skip_reason": None,
        "new_record_count": len(materials),
        "duplicate_count": seen_dup,
        "proposals": proposals,
    }
