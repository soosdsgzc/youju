from __future__ import annotations

from app.core.audit import now_iso
from app.core.errors import AppError
from app.schemas.api import ActionDismissRequest, ItemCloseRequest
from app.services.workspace import (
    all_actions,
    is_open_action,
    known_evidence_ids,
    public_action,
)


def _find_action(workspace: dict, action_id: str) -> dict:
    for action in all_actions(workspace):
        if action.get("id") == action_id:
            return action
    raise AppError(
        "ACTION_NOT_FOUND",
        f"找不到跟进动作 {action_id}。已确认的决定、提醒和其他事项未被改动；请刷新后核对当前列表。",
        404,
    )


def close_action(workspace: dict, action_id: str, req: ItemCloseRequest) -> dict:
    resolution = (req.resolution or "").strip()
    if not resolution:
        raise AppError(
            "RESOLUTION_REQUIRED",
            "收起跟进动作必须填写处理结果（例如：客户乙材料已收到）。本次未收起，动作仍保留在待跟进列表。",
            400,
        )
    target = _find_action(workspace, action_id)
    if not is_open_action(target):
        raise AppError(
            "ACTION_ALREADY_CLOSED",
            f"跟进动作 {action_id} 已经收起，无需重复处理；原处理结果和历史保持原样。",
            409,
        )
    evidence_ids: list[str] = []
    if req.evidence_ids:
        known = known_evidence_ids(workspace)
        for raw in req.evidence_ids:
            if not isinstance(raw, str) or not raw.strip():
                raise AppError("INVALID_EVIDENCE", "处理依据编号格式不对；本次未收起动作。", 400)
            canonical = raw.strip()
            if canonical not in known:
                raise AppError(
                    "INVALID_EVIDENCE",
                    f"处理依据引用了不存在的原话/记录编号：{canonical}；本次未收起动作，原内容保留。",
                    400,
                )
            if canonical not in evidence_ids:
                evidence_ids.append(canonical)
    workspace["revision"] += 1
    target["state"] = "closed"
    target["resolution"] = resolution
    target["closed_revision"] = workspace["revision"]
    if evidence_ids:
        target["resolution_evidence_ids"] = evidence_ids
    # 已收起的动作不再保留“建议收起”提示
    suggestions = workspace.get("current", {}).get("action_suggestions", [])
    workspace["current"]["action_suggestions"] = [
        s for s in suggestions if not (isinstance(s, dict) and s.get("action_id") == action_id)
    ]
    workspace["current"]["exported"] = None
    workspace["updated_at"] = now_iso()
    return target


def dismiss_action_suggestion(workspace: dict, action_id: str, req: ActionDismissRequest) -> dict:
    suggestions = workspace.get("current", {}).setdefault("action_suggestions", [])
    remaining = [
        s for s in suggestions if not (isinstance(s, dict) and s.get("action_id") == action_id)
    ]
    if len(remaining) == len(suggestions):
        raise AppError(
            "SUGGESTION_NOT_FOUND",
            f"跟进动作 {action_id} 当前没有待确认的收起建议；动作和决定保持不变。",
            404,
        )
    workspace["current"]["action_suggestions"] = remaining
    workspace["current"]["exported"] = None
    workspace["revision"] += 1
    workspace["updated_at"] = now_iso()
    return {"dismissed": len(suggestions) - len(remaining)}


def action_public(action: dict) -> dict:
    return public_action(action)
