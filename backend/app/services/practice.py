"""Make an isolated, editable copy of the public, already reviewed example."""

from __future__ import annotations

import json

from app.core.config import PROJECT_DIR
from app.core.errors import AppError
from app.schemas.model import ModelResponse
from app.services import csv_io, validation
from app.services.conversation import Journal
from app.services.workspace import build_preview, inspect_records, make_workspace


def open_practice(store, max_bytes, question=""):
    frontend = PROJECT_DIR / "frontend"
    examples = frontend / "public" / "examples"
    try:
        table = csv_io.parse_task_table((examples / "tasks.csv").read_bytes(), "任务表.csv", max_bytes)
        chat = csv_io.parse_chat_file((examples / "chat.csv").read_bytes(), "项目群聊.csv", max_bytes)
        recorded = json.loads((frontend / "app/example/analysis.json").read_text(encoding="utf-8"))
        if recorded["tasks"] != table["tasks"] or recorded["chats"] != chat["records"]:
            raise ValueError("Example files do not match the saved analysis")
        w = make_workspace(store, table, chat)
        proposals = validation.validate_proposals(
            ModelResponse.model_validate(recorded), w, inspect_records(w)["materials"]
        )
    except (OSError, ValueError, KeyError, validation.ProposalValidationError) as exc:
        raise AppError("EXAMPLE_ERROR", "示例资料与核对记录不匹配。仍可使用自己的文件。", 500) from exc
    current = w["current"]
    for key in ("decisions", "risks", "actions", "items", "unchanged"):
        current[key] = proposals.get(key, [])
    current["analyzed_ids"] = [message["编号"] for message in chat["records"]]
    current["analysis_attempted"] = True
    current["analysis"] = {
        "status": "completed",
        "calls": 0,
        "retries": 0,
        "duration_ms": 0,
        "new_record_count": len(chat["records"]),
        "duplicate_count": 0,
    }
    w["practice"] = True
    if question:
        Journal.current(store, w).seed(w, question)
    store.save(w)
    return build_preview(w)
