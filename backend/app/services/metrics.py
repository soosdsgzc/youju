from __future__ import annotations

import math

from app.core.audit import now_iso
from app.core.errors import AppError
from app.schemas.api import EffortRequest
from app.services.workspace import EFFORT_CATEGORIES, next_number


def _clean_minutes(raw: dict[str, float], label: str) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise AppError("INVALID_EFFORT", f"{label}需要按六个阶段填写人分钟数，未保存。", 400)
    missing = [k for k in EFFORT_CATEGORIES if k not in raw]
    extra = [k for k in raw if k not in EFFORT_CATEGORIES]
    if missing or extra:
        detail = []
        if missing:
            detail.append("缺少：" + "、".join(missing))
        if extra:
            detail.append("多出：" + "、".join(str(x) for x in extra))
        raise AppError(
            "INVALID_EFFORT",
            f"{label}的阶段应为 {'、'.join(EFFORT_CATEGORIES)}（{'；'.join(detail)}）。未保存，原记录保留。",
            400,
        )
    cleaned: dict[str, float] = {}
    for key in EFFORT_CATEGORIES:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AppError("INVALID_EFFORT", f"{label}「{key}」必须是数字（人分钟）。未保存，原记录保留。", 400)
        number = float(value)
        if not math.isfinite(number) or number < 0 or number > 100000:
            raise AppError(
                "INVALID_EFFORT",
                f"{label}「{key}」需在 0–100000 人分钟之间。未保存，原记录保留。",
                400,
            )
        cleaned[key] = round(number, 2)
    return cleaned


def record_effort(workspace: dict, req: EffortRequest) -> dict:
    manual = _clean_minutes(req.manual_minutes, "手工方式")
    tool = _clean_minutes(req.tool_minutes, "工具方式")
    manual_total = round(sum(manual.values()), 2)
    tool_total = round(sum(tool.values()), 2)
    quality_passed = bool(req.quality_passed)
    net_saved = round(manual_total - tool_total, 2) if quality_passed else None
    metrics = workspace.setdefault("metrics", {"analysis_runs": [], "batches": [], "effort": []})
    efforts = metrics.setdefault("effort", [])
    seq = next_number(efforts, "EF")
    record: dict = {
        "id": f"EF{seq}",
        "batch_id": workspace.get("batch_id"),
        "batch_seq": int(workspace.get("batch_seq", 1)),
        "saved_at": now_iso(),
        "quality_passed": quality_passed,
        "quality_note": (req.quality_note or "").strip(),
        "notes": (req.notes or "").strip(),
        "manual_minutes": manual,
        "tool_minutes": tool,
        "manual_total": manual_total,
        "tool_total": tool_total,
        "net_saved": net_saved,
    }
    efforts.append(record)
    workspace["updated_at"] = now_iso()
    return record
