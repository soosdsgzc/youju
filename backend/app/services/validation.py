from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from app.schemas.model import ModelResponse
from app.services import history, permissions
from app.services.workspace import is_active_deferred, is_open_action, next_number


class ProposalValidationError(Exception):
    """模型输出未通过结构或业务规则校验（触发有限重试或统一失败）。"""


# 通用语义护栏：所有对外承诺 / 已执行动作的表述都必须能在所引原话里找到明确依据。
# 只检查断言性字段（summary / proposed / next_action），不检查 reason / uncertain_points / questions，
# 避免把“不能写成已发”之类的解释或追问误判为断言。
COMMITMENT_CLAIM_RE = re.compile(r"承诺|答应")
COMMITMENT_EVIDENCE_RE = re.compile(
    r"承诺|答应|"
    r"已经?[^。；\n]{0,10}(?:跟|和|向|对)[^。；\n]{0,10}(?:说|讲|沟通|告知|确认|表示|表达)|"
    r"(?:跟|和|向|对)[^。；\n]{0,10}(?:说|讲|沟通|告知)(?:过|了)|"
    r"通知|告知|对外|发布|发文"
)
EXECUTION_CLAIM_RE = re.compile(
    r"已(?:经)?(?:发送|发出|发给|发测试版|发版|发布|上线|交付|交给|提交|通知|告知|转交|寄出)|"
    r"已发测试版|已发版|已上线|已交付|已提交|已通知|已告知|已经发(?:送|出|给|测试版|版|布)"
)
EXECUTION_EVIDENCE_RE = re.compile(
    r"(?:已|已经)(?:经)?(?:发送|发出|发给|发测试版|发版|发布|上线|交付|交给|提交|通知|告知|转交|寄出)|"
    r"已发(?:送|出|给|测试版|版|布)|已交|已提交|已经交|"
    r"[^。；\n]{0,6}(?:发|交|送|通知|提交)了|"
    r"已经?[^。；\n]{0,10}(?:跟|和|向|对)[^。；\n]{0,10}(?:说|讲|沟通|告知)"
)


def _cited_evidence_text(ids: list[str], evidence_map: dict[str, dict]) -> str:
    parts = []
    for eid in ids:
        record = evidence_map.get(eid)
        if record:
            parts.append(str(record.get("内容", "")))
    return "\n".join(parts)


def _task_match_text(task: dict, text: str) -> bool:
    return permissions.task_identified_in_text(text, task)


def _check_grounded_claims(
    texts: list[str],
    evidence_ids: list[str],
    evidence_map: dict[str, dict],
    ctx: str,
    task_id: str,
) -> None:
    joined = "\n".join(t for t in texts if isinstance(t, str) and t.strip())
    if not joined:
        return
    evidence_text = _cited_evidence_text(evidence_ids, evidence_map)
    if COMMITMENT_CLAIM_RE.search(joined) and not COMMITMENT_EVIDENCE_RE.search(evidence_text):
        raise ProposalValidationError(
            f"{ctx}（{task_id}）写到“承诺/答应”等对外承诺，但所引证据原话没有明确承诺或已经对外沟通的表述；"
            "证据不足时请写成内部请求/分歧或列入待核实，不能自行补全对外承诺"
        )
    if EXECUTION_CLAIM_RE.search(joined) and not EXECUTION_EVIDENCE_RE.search(evidence_text):
        raise ProposalValidationError(
            f"{ctx}（{task_id}）写到“已发/已发送/已发布/已上线/已交付/已通知”等已完成动作，"
            "但所引证据原话没有明确说明该动作已经完成；计划执行只能写成计划/下一步，不能写成已完成"
        )


def extract_json_object(text: str) -> dict:
    if not isinstance(text, str) or not text.strip():
        raise ProposalValidationError("模型返回为空")
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    try:
        obj = json.loads(s)
    except json.JSONDecodeError:
        pass
    except (ValueError, RecursionError) as exc:
        raise ProposalValidationError("模型返回的 JSON 数值超限或嵌套层级过深") from exc
    else:
        if not isinstance(obj, dict):
            raise ProposalValidationError("模型返回的顶层必须是 JSON 对象")
        return obj
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ProposalValidationError("模型返回不是可解析的 JSON 对象")
    try:
        obj = json.loads(s[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ProposalValidationError(f"模型返回 JSON 无法解析：{exc.msg}")
    except (ValueError, RecursionError) as exc:
        raise ProposalValidationError("模型返回的 JSON 数值超限或嵌套层级过深") from exc
    if not isinstance(obj, dict):
        raise ProposalValidationError("模型返回的顶层不是 JSON 对象")
    return obj


def parse_model_response(text: str) -> ModelResponse:
    obj = extract_json_object(text)
    # 旧版回复不含 actions / action_updates，仍需有可识别的核对字段。
    if not ModelResponse.model_fields.keys() & obj.keys():
        raise ProposalValidationError("未返回任何核对字段，请按约定填写各数组，没有内容时使用 []")
    try:
        return ModelResponse.model_validate(obj)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(x) for x in first.get("loc", [])) or "顶层"
        raise ProposalValidationError(f"返回结构不符合约定（{loc}：{first.get('msg', '校验失败')}）")


def _next_number(ids: list[Any], prefix: str) -> int:
    highest = 0
    for item in ids:
        if isinstance(item, str) and item.startswith(prefix) and item[len(prefix) :].isdigit():
            highest = max(highest, int(item[len(prefix) :]))
    return highest + 1


def validate_proposals(response: ModelResponse, workspace: dict, materials: list[dict]) -> dict:
    tasks_by_id = {t["编号"]: t for t in workspace["task_table"]["tasks"]}
    history_quotes = workspace.get("history", {}).get("quotes", {}) or {}

    # 可用证据：本批新增聊天 + 已保存的未结原话（不发整列第七列、不允许引用未提供的旧消息）
    evidence_map: dict[str, dict] = {}
    provided_history = {
        eid
        for dec in workspace["history"].get("decisions", []) + workspace["current"].get("decisions", [])
        if is_active_deferred(dec)
        for eid in dec.get("evidence_ids", [])
    }
    for qid, quote in history_quotes.items():
        if qid not in provided_history:
            continue
        evidence_map[qid] = {
            "编号": qid,
            "时间": quote.get("time", ""),
            "来源": quote.get("source", ""),
            "内容": quote.get("content", ""),
        }
    alias_map: dict[str, str] = {}
    material_by_key: dict[str, dict] = {}
    for material in materials:
        rec = material["record"]
        key = material["evidence_key"]
        record_for_check = {field: rec.get(field, "") for field in history.CHAT_FIELDS}
        record_for_check["evidence_key"] = key
        evidence_map[key] = record_for_check
        material_by_key[key] = material
        if material.get("is_correction") and rec.get("编号") not in history_quotes:
            # 旧版本没有保存原话时，普通编号可以指向当前（更正后）版本
            alias_map[rec.get("编号", "")] = key
    allowed_ids = set(evidence_map.keys())

    def check_evidence(ids: list[str], ctx: str, previous: set[str] | None = None) -> list[str]:
        if not isinstance(ids, list) or not ids:
            raise ProposalValidationError(f"{ctx} 缺少依据编号（evidence_ids）")
        cleaned: list[str] = []
        for eid in ids:
            if not isinstance(eid, str) or not eid.strip():
                raise ProposalValidationError(f"{ctx} 的依据编号格式不对")
            canonical = alias_map.get(eid, eid)
            if canonical not in allowed_ids and (not previous or canonical not in previous):
                raise ProposalValidationError(f"{ctx} 引用了不存在的依据编号：{eid}")
            if canonical not in cleaned:
                cleaned.append(canonical)
        return cleaned

    def check_task_grounding(task: dict, ids: list[str], ctx: str) -> None:
        """如果引用的原话明确点了别的任务、却完全没点到本任务，拒绝张冠李戴。

        例：不能拿 W-01 的交接原话去改 W-04 的责任人。
        口语化原话没有出现任何任务编号时仍允许合理归纳。
        """
        evidence_text = _cited_evidence_text(ids, evidence_map)
        if _task_match_text(task, evidence_text):
            return
        others = [
            tid
            for tid in tasks_by_id
            if tid != task.get("编号")
            and tid
            and permissions.contains_task_id(evidence_text, tid)
        ]
        if others:
            raise ProposalValidationError(
                f"{ctx} 引用的原话明确提到其他任务（{'、'.join(others)}），"
                "没有提到本任务，不能据此修改本任务；请把建议改归对应任务，或列为待核实"
            )

    deferred_by_id: dict[str, dict] = {}
    for dec in workspace.get("history", {}).get("decisions", []) + workspace.get("current", {}).get("decisions", []):
        if is_active_deferred(dec):
            deferred_by_id[dec["id"]] = dec

    all_decisions = workspace.get("history", {}).get("decisions", []) + workspace.get("current", {}).get("decisions", [])
    all_items = workspace.get("history", {}).get("items", []) + workspace.get("current", {}).get("items", [])
    all_risks = workspace.get("history", {}).get("risks", []) + workspace.get("current", {}).get("risks", [])

    next_decision = _next_number([d.get("id") for d in all_decisions], "K")
    next_item = _next_number([i.get("id") for i in all_items], "G")
    next_risk = _next_number([r.get("id") for r in all_risks], "R")

    decisions_out: list[dict] = []
    claimed_fields: dict[tuple[str, str], str] = {}

    for idx, md in enumerate(response.decisions):
        ctx = f"decisions[{idx}]"
        task = tasks_by_id.get(md.task_id)
        if task is None:
            raise ProposalValidationError(f"{ctx} 引用了不存在的任务编号：{md.task_id}")
        if not md.summary.strip():
            raise ProposalValidationError(f"{ctx}（{md.task_id}）缺少摘要")
        if not md.changes:
            raise ProposalValidationError(f"{ctx}（{md.task_id}）没有要修改的字段")
        evidence_ids = check_evidence(md.evidence_ids, f"{ctx}（{md.task_id}）")
        check_task_grounding(task, evidence_ids, f"{ctx}（{md.task_id}）")

        changes_out: list[dict] = []
        fields_here: set[str] = set()
        for ci, change in enumerate(md.changes):
            cctx = f"{ctx}.changes[{ci}]"
            if not permissions.can_modify_field(change.field):
                raise ProposalValidationError(
                    f"{cctx} 字段「{change.field}」不允许修改（只能修改 {'、'.join(history.CHANGEABLE_FIELDS)}）"
                )
            if change.field in fields_here:
                raise ProposalValidationError(f"{cctx} 同一决定里重复修改字段「{change.field}」")
            fields_here.add(change.field)
            proposed = str(change.proposed).strip()
            if not proposed:
                raise ProposalValidationError(f"{cctx}（{md.task_id}.{change.field}）建议值为空")
            before = task.get(change.field, "")
            if proposed == before:
                raise ProposalValidationError(
                    f"{cctx}（{md.task_id}.{change.field}）建议值与载入值相同，变更非空不成立"
                )
            key = (md.task_id, change.field)
            if key in claimed_fields:
                raise ProposalValidationError(
                    f"同一字段出现多条候选：{md.task_id} · {change.field}（{claimed_fields[key]} 与 {ctx}），不能靠确认顺序互相覆盖"
                )
            claimed_fields[key] = ctx
            change_out: dict = {
                "field": change.field,
                "before": before,
                "proposed": proposed,
                "after": before,
            }
            if change.evidence_ids:
                change_out["evidence_ids"] = check_evidence(
                    change.evidence_ids, f"{cctx}（{md.task_id}.{change.field}）"
                )
                check_task_grounding(task, change_out["evidence_ids"], cctx)
                _check_grounded_claims([proposed], change_out["evidence_ids"], evidence_map, cctx, md.task_id)
            changes_out.append(change_out)

        related = md.related_decision_id
        if related:
            old = deferred_by_id.get(related)
            if old is None:
                raise ProposalValidationError(f"{ctx} 关联的暂缓决定 {related} 不存在或不是暂缓状态")
            if old.get("task_id") != md.task_id:
                raise ProposalValidationError(
                    f"{ctx} 关联的暂缓决定属于任务 {old.get('task_id')}，不能跨任务合并"
                )

        # 原模型只给整组依据时沿用原规则。显式标明字段依据后，分别验证，
        # 再把全部引用纳入决定，预览、拆分和后续人工确认都能看到同一组证据。
        decision_evidence_ids = list(dict.fromkeys(
            evidence_ids + [eid for c in changes_out for eid in c.get("evidence_ids", [])]
        ))
        if decision_evidence_ids != evidence_ids:
            for c in changes_out:
                c.setdefault("evidence_ids", list(evidence_ids))
        claim_sources = [
            c.get("evidence_ids") or evidence_ids for c in changes_out
            if permissions.contains_acceptance_claim(c["proposed"])
        ]
        if md.acceptance_claim and not claim_sources:
            claim_sources.append(evidence_ids)
        needs_acceptance = bool(claim_sources)
        tasks = workspace["task_table"]["tasks"]
        for ids in claim_sources:
            if not any(permissions.is_acceptance_evidence(evidence_map[eid], task, tasks) for eid in ids):
                raise ProposalValidationError(
                    f"{ctx}（{md.task_id}）涉及写入「已验收」类结论，但字段依据里没有该任务的项目负责人明确验收原话"
                    "（疑问、计划、附条件表态、否定、自测或客服核查都不能作为验收依据）"
                )
        for c in changes_out:
            if c["field"] != "验收条件" or c["proposed"] == c["before"]:
                continue
            if not any(
                permissions.is_acceptance_criteria_approval(evidence_map[eid], task, tasks)
                for eid in c.get("evidence_ids") or evidence_ids
            ):
                raise ProposalValidationError(
                    f"{ctx}（{md.task_id}）拟修改「验收条件」，但字段依据里没有同一任务「项目负责人」明确批准或变更验收条件的原话；"
                    "客户补充材料的销售/客服转述、收到材料、对其他任务的批准、同号未批准旧版、疑问、计划或否定都不能作为依据。"
                    "请保留验收条件原值，把客户细则放入待核实事项或跟进动作"
                )
        _check_grounded_claims(
            [md.summary] + [c["proposed"] for c in changes_out],
            decision_evidence_ids,
            evidence_map,
            ctx,
            md.task_id,
        )

        decision: dict = {
            "id": f"K{next_decision}",
            "task_id": md.task_id,
            "state": "pending",
            "summary": md.summary.strip(),
            "evidence_ids": decision_evidence_ids,
            "changes": changes_out,
            "reason": md.reason.strip(),
            "ai_reason": md.reason.strip(),
            "origin": "current",
        }
        next_decision += 1
        if md.uncertain_points:
            pts = [p.strip() for p in md.uncertain_points if isinstance(p, str) and p.strip()]
            if pts:
                decision["uncertain_points"] = pts
        if related:
            decision["related_decision_id"] = related
        if needs_acceptance:
            decision["acceptance_claim"] = True
            decision["requires_acceptance_confirmation"] = True
        decisions_out.append(decision)

    risks_out: list[dict] = []
    for idx, mr in enumerate(response.risks):
        ctx = f"risks[{idx}]"
        if mr.task_id not in tasks_by_id:
            raise ProposalValidationError(f"{ctx} 引用了不存在的任务编号：{mr.task_id}")
        if not mr.summary.strip():
            raise ProposalValidationError(f"{ctx}（{mr.task_id}）缺少摘要")
        ev = check_evidence(mr.evidence_ids, f"{ctx}（{mr.task_id}）")
        _check_grounded_claims(
            [mr.summary, mr.next_action],
            ev,
            evidence_map,
            ctx,
            mr.task_id,
        )
        risk = {
            "id": f"R{next_risk}",
            "task_id": mr.task_id,
            "summary": mr.summary.strip(),
            "evidence_ids": ev,
            "next_action": mr.next_action.strip(),
            "origin": "current",
        }
        next_risk += 1
        risks_out.append(risk)

    items_out: list[dict] = []
    for idx, mi in enumerate(response.items):
        ctx = f"items[{idx}]"
        if not mi.summary.strip():
            raise ProposalValidationError(f"{ctx} 缺少摘要")
        ev = check_evidence(mi.evidence_ids, ctx)
        item: dict = {
            "id": f"G{next_item}",
            "kind": mi.kind,
            "summary": mi.summary.strip(),
            "evidence_ids": ev,
            "origin": "current",
            "state": "open",
        }
        next_item += 1
        if mi.kind == "to_create":
            item["owner"] = (mi.owner or "").strip() or "未定"
            item["due"] = (mi.due or "").strip() or "未定"
        else:
            questions = [q.strip() for q in mi.questions if isinstance(q, str) and q.strip()]
            item["questions"] = questions or ["请补充能判断归属的具体页面、操作或对象"]
        if mi.reason.strip():
            item["reason"] = mi.reason.strip()
        if mi.kind == "to_verify":
            # 待核实问题保持中立：不点名依据中没有出现的任务，不把猜测写进问题
            evidence_text = _cited_evidence_text(ev, evidence_map)
            generated_text = "\n".join([mi.summary, *item["questions"]])
            for task in tasks_by_id.values():
                if not _task_match_text(task, generated_text):
                    continue
                # 依据中直接出现任务编号/工作项，或与工作项有可识别的词语重合
                # （例如“客户丙按交付项目查看费用”对应工作项“按项目查看费用”），
                # 视为有依据；只有完全无关联地点名任务才拦截。
                related = _task_match_text(task, evidence_text)
                if not related:
                    title = str(task.get("工作项", "")).strip()
                    bigrams = {title[i : i + 2] for i in range(max(0, len(title) - 1))}
                    related = any(b in evidence_text for b in bigrams)
                if not related:
                    raise ProposalValidationError(
                        f"{ctx} 在待核实线索里点名了依据中没有出现的任务 {task.get('编号')}（{task.get('工作项', '')}）；"
                        "待核实问题应保持中立，只问具体页面、操作步骤、预期结果和实际表现，"
                        "不能推测归属、原因或责任人"
                    )
        _check_grounded_claims(
            [mi.summary],
            ev,
            evidence_map,
            ctx,
            "全表事项",
        )
        items_out.append(item)

    # 跟进动作（非字段改动、需要某人继续办的事项）
    all_action_entries = workspace.get("history", {}).get("actions", []) + workspace.get("current", {}).get("actions", [])
    active_actions_by_id = {
        a.get("id"): a for a in all_action_entries if isinstance(a, dict) and a.get("id") and is_open_action(a)
    }
    existing_open_signatures = {
        (a.get("task_id"), str(a.get("summary", "")).strip())
        for a in active_actions_by_id.values()
    }
    next_action = next_number(all_action_entries, "F")
    actions_out: list[dict] = []
    for idx, ma in enumerate(response.actions):
        ctx = f"actions[{idx}]"
        if not ma.summary.strip():
            raise ProposalValidationError(f"{ctx} 缺少跟进动作摘要")
        ev = check_evidence(ma.evidence_ids, ctx)
        if ma.task_id:
            task = tasks_by_id.get(ma.task_id)
            if task is None:
                raise ProposalValidationError(f"{ctx} 引用了不存在的任务编号：{ma.task_id}")
            check_task_grounding(task, ev, f"{ctx}（{ma.task_id}）")
        _check_grounded_claims(
            [ma.summary],
            ev,
            evidence_map,
            ctx,
            ma.task_id or "全表",
        )
        summary = ma.summary.strip()
        sig = (ma.task_id, summary)
        if sig in existing_open_signatures:
            continue
        action: dict = {
            "id": f"F{next_action}",
            "task_id": ma.task_id,
            "summary": summary,
            "owner": (ma.owner or "").strip() or "未定",
            "due": (ma.due or "").strip() or "未定",
            "evidence_ids": ev,
            "origin": "current",
            "state": "open",
        }
        if ma.reason.strip():
            action["reason"] = ma.reason.strip()
        next_action += 1
        existing_open_signatures.add(sig)
        actions_out.append(action)

    # 模型根据新依据判断旧跟进动作可收起的建议；必须由人确认，不自动关闭
    suggestions_out: list[dict] = []
    next_suggestion = next_number(workspace.get("current", {}).get("action_suggestions", []), "AS")
    seen_update_ids: set[str] = set()
    for idx, mu in enumerate(response.action_updates):
        ctx = f"action_updates[{idx}]"
        if mu.action_id in seen_update_ids:
            raise ProposalValidationError(f"{ctx} 对同一条跟进动作 {mu.action_id} 重复给出收起建议")
        action = active_actions_by_id.get(mu.action_id)
        if action is None:
            raise ProposalValidationError(
                f"{ctx} 引用的跟进动作 {mu.action_id} 不存在或已经收起，不能重复收起"
            )
        resolution = mu.resolution.strip()
        if not resolution:
            raise ProposalValidationError(f"{ctx}（{mu.action_id}）缺少处理结果")
        # 旧动作的原话允许共列，不能代替证明完成的本批新消息。
        # 只用本批证据判定归属与完成状态，避免旧引用掩盖其他任务的进展。
        previous = set(action.get("evidence_ids", [])) & history_quotes.keys()
        ev = check_evidence(mu.evidence_ids, ctx, previous)
        fresh = [eid for eid in ev if eid in material_by_key]
        if not fresh:
            raise ProposalValidationError(f"{ctx}（{mu.action_id}）缺少本批证明完成的新消息，不能建议收起")
        task = tasks_by_id.get(action.get("task_id"))
        if task:
            check_task_grounding(task, fresh, ctx)
        _check_grounded_claims(
            [resolution],
            fresh,
            evidence_map,
            ctx,
            action.get("task_id") or "全表",
        )
        suggestion = {
            "id": f"AS{next_suggestion}",
            "action_id": mu.action_id,
            "task_id": action.get("task_id"),
            "action_summary": action.get("summary", ""),
            "resolution": resolution,
            "evidence_ids": ev,
            "origin": "current",
        }
        if mu.reason.strip():
            suggestion["reason"] = mu.reason.strip()
        next_suggestion += 1
        seen_update_ids.add(mu.action_id)
        suggestions_out.append(suggestion)

    unchanged_out: list[dict] = []
    unchanged_tasks: set[str] = set()
    material_text = "\n".join(
        history.normalize_newlines(m["record"].get("内容", "")) for m in materials
    )
    touched_tasks = {md.task_id for md in response.decisions}
    touched_tasks.update(mr.task_id for mr in response.risks)
    touched_tasks.update(ma.task_id for ma in response.actions if ma.task_id)
    for idx, mu in enumerate(response.unchanged):
        ctx = f"unchanged[{idx}]"
        if mu.task_id not in tasks_by_id:
            raise ProposalValidationError(f"{ctx} 引用了不存在的任务编号：{mu.task_id}")
        if mu.task_id in unchanged_tasks:
            raise ProposalValidationError(f"{ctx} 任务 {mu.task_id} 在 unchanged 中重复出现")
        unchanged_tasks.add(mu.task_id)
        task = tasks_by_id[mu.task_id]
        explicitly_mentioned = _task_match_text(task, material_text) or mu.task_id in touched_tasks
        valid_ev: list[str] = []
        invalid_ev = False
        if isinstance(mu.evidence_ids, list):
            for raw in mu.evidence_ids:
                if not isinstance(raw, str) or not raw.strip():
                    invalid_ev = True
                    continue
                canonical = alias_map.get(raw, raw)
                if canonical in allowed_ids:
                    if canonical not in valid_ev:
                        valid_ev.append(canonical)
                else:
                    invalid_ev = True
        if not explicitly_mentioned:
            # 本批未提及的任务由程序自动保留原值；不要求模型为它输出说明，
            # 模型若顺手输出了无依据的“保持原样”也直接忽略，不阻断整批。
            if valid_ev and not invalid_ev and mu.reason.strip():
                unchanged_out.append(
                    {
                        "task_id": mu.task_id,
                        "reason": mu.reason.strip(),
                        "evidence_ids": valid_ev,
                        "origin": "current",
                    }
                )
            continue
        if not mu.reason.strip():
            raise ProposalValidationError(f"{ctx}（{mu.task_id}）提到该任务却缺少保持原样的原因")
        ev = check_evidence(mu.evidence_ids, f"{ctx}（{mu.task_id}）")
        unchanged_out.append(
            {
                "task_id": mu.task_id,
                "reason": mu.reason.strip(),
                "evidence_ids": ev,
                "origin": "current",
            }
        )

    # 程序兜底：模型没有解释的新增记录不能被静默丢弃，列入待核实线索
    referenced: set[str] = set()
    for dec in decisions_out:
        referenced.update(dec.get("evidence_ids", []))
        for ch in dec.get("changes", []):
            referenced.update(ch.get("evidence_ids", []))
    for risk in risks_out:
        referenced.update(risk.get("evidence_ids", []))
    for item in items_out:
        referenced.update(item.get("evidence_ids", []))
    for action in actions_out:
        referenced.update(action.get("evidence_ids", []))
    for suggestion in suggestions_out:
        referenced.update(suggestion.get("evidence_ids", []))
    for item in unchanged_out:
        referenced.update(item.get("evidence_ids", []))

    auto_items = 0
    for material in materials:
        key = material["evidence_key"]
        rec = material["record"]
        if not key or key in referenced:
            continue
        content = history.normalize_newlines(rec.get("内容", "")).replace("\n", " ").strip()
        summary = f"未归属的新记录：{content[:40]}" + ("…" if len(content) > 40 else "")
        items_out.append(
            {
                "id": f"G{next_item}",
                "kind": "to_verify",
                "summary": summary or f"未归属的新记录：{rec.get('编号', key)}",
                "evidence_ids": [key],
                "questions": ["这条记录涉及哪项工作或什么行动？"],
                "reason": "模型没有说明这条新增记录的处理方式，程序自动列入待核实。",
                "origin": "current",
                "auto_generated": True,
                "state": "open",
            }
        )
        next_item += 1
        auto_items += 1

    return {
        "decisions": decisions_out,
        "risks": risks_out,
        "items": items_out,
        "actions": actions_out,
        "action_suggestions": suggestions_out,
        "unchanged": unchanged_out,
        "auto_items": auto_items,
    }
