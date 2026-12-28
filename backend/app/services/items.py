from __future__ import annotations

from app.core.audit import now_iso
from app.core.errors import AppError
from app.schemas.api import ItemCloseRequest
from app.services.workspace import is_open_item, known_evidence_ids


def close_item(workspace: dict, item_id: str, req: ItemCloseRequest) -> dict:
    resolution = (req.resolution or "").strip()
    if not resolution:
        raise AppError("RESOLUTION_REQUIRED", "收起待办事项必须填写处理结果（去向或核实依据）。", 400)

    target = None
    for item in workspace.get("history", {}).get("items", []) + workspace.get("current", {}).get("items", []):
        if item.get("id") == item_id:
            target = item
            break
    if target is None:
        raise AppError("ITEM_NOT_FOUND", f"找不到全表事项 {item_id}。", 404)
    if not is_open_item(target):
        raise AppError("ITEM_ALREADY_CLOSED", f"全表事项 {item_id} 已经收起，无需重复处理。", 409)

    evidence_ids: list[str] = []
    if req.evidence_ids:
        known = known_evidence_ids(workspace)
        for raw in req.evidence_ids:
            if not isinstance(raw, str) or not raw.strip():
                raise AppError("INVALID_EVIDENCE", "处理依据编号格式不对。", 400)
            canonical = raw.strip()
            if canonical not in known:
                raise AppError("INVALID_EVIDENCE", f"处理依据引用了不存在的原话/记录编号：{canonical}。", 400)
            if canonical not in evidence_ids:
                evidence_ids.append(canonical)

    workspace["revision"] += 1
    target["state"] = "closed"
    target["resolution"] = resolution
    target["closed_revision"] = workspace["revision"]
    if evidence_ids:
        target["resolution_evidence_ids"] = evidence_ids
    workspace["current"]["exported"] = None
    workspace["updated_at"] = now_iso()
    return target
