from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def audit(data_dir: Path, event: str, **fields) -> None:
    """追加一行脱敏审计日志。调用方不得传入密钥、完整提示词或原始聊天正文。"""
    record = {"ts": now_iso(), "event": event}
    for key, value in fields.items():
        if value is not None:
            record[key] = value
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with open(data_dir / "audit.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # 审计失败不阻断主流程，也不吞掉业务错误
        pass
