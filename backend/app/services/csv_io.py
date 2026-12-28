from __future__ import annotations

import csv
import io
from collections import Counter
from pathlib import Path
from threading import Lock

from app.core.errors import AppError
from app.services import history

_csv_limit_lock = Lock()


def validate_filename(filename: str | None) -> str:
    if not filename or not isinstance(filename, str):
        raise AppError("INVALID_FILENAME", "上传文件缺少文件名。")
    name = filename.strip()
    if (
        not name
        or "/" in name
        or "\\" in name
        or any(ord(c) < 32 or ord(c) == 127 for c in name)
        or name in (".", "..")
        or len(name) > 200
    ):
        raise AppError("INVALID_FILENAME", "文件名不合法：请只上传文件名本身，不要包含路径或特殊分隔符。")
    if Path(name).suffix.lower() != ".csv":
        raise AppError("UNSUPPORTED_FILE_TYPE", f"文件「{name}」不是 CSV。本产品只接收 UTF-8 编码的 .csv 文件。")
    return name


def decode_csv_bytes(raw: bytes, filename: str, max_bytes: int) -> tuple[str, bool]:
    if len(raw) > max_bytes:
        raise AppError(
            "FILE_TOO_LARGE",
            f"文件「{filename}」超过大小上限（{max_bytes // (1024 * 1024)} MB）。",
            413,
        )
    if len(raw) == 0:
        raise AppError("EMPTY_FILE", f"文件「{filename}」是空文件。")
    if b"\x00" in raw:
        raise AppError("INVALID_ENCODING", f"文件「{filename}」包含二进制内容，不是有效的 UTF-8 CSV。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(
            "INVALID_ENCODING",
            f"文件「{filename}」不是有效的 UTF-8 编码（第 {exc.start} 字节附近）。请另存为 UTF-8 CSV 后重新上传。",
        )
    # 有些工具会在带 BOM 的文件上再次加 BOM；去掉开头重复的 BOM 字符
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    if not text.strip():
        raise AppError("EMPTY_FILE", f"文件「{filename}」没有可读取的内容。")
    return text, raw.startswith(b"\xef\xbb\xbf")


def _read_rows(text: str, filename: str) -> list[list[str]]:
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        # 文件字节数已受上传限制。第七列随核对历史增长，可能超过 csv 的默认
        # 128 Ki 字符限制。该设置为进程共享，解析后恢复，避免并发请求互相影响。
        with _csv_limit_lock:
            previous = csv.field_size_limit()
            try:
                csv.field_size_limit(max(previous, len(text)))
                rows = list(reader)
            finally:
                csv.field_size_limit(previous)
    except csv.Error as exc:
        raise AppError(
            "INVALID_CSV",
            f"文件「{filename}」第 {reader.line_num} 行附近的 CSV 格式不正确，请检查引号是否成对、列之间是否用英文逗号分隔。",
        ) from exc
    if not rows:
        raise AppError("INVALID_CSV", f"文件「{filename}」没有表头。")
    return rows


def _check_header(header: list[str], expected: list[str], filename: str, kind: str) -> None:
    if any(name == "" for name in header):
        raise AppError("INVALID_CSV", f"文件「{filename}」第 1 行存在空列名。")
    _check_duplicates(header, filename)
    if header != expected:
        missing = [h for h in expected if h not in header]
        extra = [h for h in header if h not in expected]
        problems = []
        if missing:
            problems.append(f"缺少列：{'、'.join(missing)}")
        if extra:
            problems.append(f"多出列：{'、'.join(extra)}")
        if not problems:
            problems.append(f"列顺序不对，应为：{'、'.join(expected)}")
        raise AppError(
            "INVALID_CSV",
            f"文件「{filename}」第 1 行{kind}列名不符合要求（{'；'.join(problems)}）。",
        )


def _check_duplicates(header: list[str], filename: str) -> None:
    dupes = [name for name, count in Counter(header).items() if count > 1]
    if dupes:
        raise AppError("INVALID_CSV", f"文件「{filename}」第 1 行列名重复：{'、'.join(dupes)}。")


def parse_task_table(raw: bytes, filename: str | None, max_bytes: int) -> dict:
    name = validate_filename(filename)
    text, has_bom = decode_csv_bytes(raw, name, max_bytes)
    rows = _read_rows(text, name)
    header = [str(c).strip() for c in rows[0]]

    if len(header) == len(history.TASK_FIELDS):
        expected = list(history.TASK_FIELDS)
        has_history_col = False
    elif len(header) == len(history.TASK_FIELDS) + 1:
        expected = list(history.TASK_FIELDS) + [history.HISTORY_COLUMN]
        has_history_col = True
    else:
        _check_duplicates(header, name)
        missing = [h for h in history.TASK_FIELDS if h not in header]
        extra = [h for h in header if h not in history.TASK_FIELDS + [history.HISTORY_COLUMN]]
        problems = []
        if missing:
            problems.append(f"缺少列：{'、'.join(missing)}")
        if extra:
            problems.append(f"多出列：{'、'.join(extra)}")
        problems.append("任务表应为 6 列，或带第七列「核对记录」共 7 列")
        raise AppError(
            "INVALID_CSV",
            f"文件「{name}」第 1 行任务表列名不符合要求（{'；'.join(problems)}）。",
        )

    _check_header(header, expected, name, "任务表")

    tasks: list[dict] = []
    seen_ids: dict[str, int] = {}
    history_rows: list[tuple[int, str, str]] = []

    for row_no, row in enumerate(rows[1:], start=2):
        if not any(str(cell).strip() for cell in row):
            continue
        if len(row) != len(header):
            raise AppError(
                "INVALID_CSV",
                f"文件「{name}」第 {row_no} 行有 {len(row)} 列，应为 {len(header)} 列。",
            )
        record = {header[i]: row[i] for i in range(len(header))}
        task_id = record.get("编号", "")
        if not task_id.strip():
            raise AppError("INVALID_CSV", f"文件「{name}」第 {row_no} 行「编号」为空。")
        if task_id in seen_ids:
            raise AppError(
                "INVALID_CSV",
                f"文件「{name}」第 {seen_ids[task_id]} 行和第 {row_no} 行「编号」冲突（重复）：{task_id}。",
            )
        seen_ids[task_id] = row_no
        task = {field: record.get(field, "") for field in history.TASK_FIELDS}
        tasks.append(task)
        if has_history_col:
            history_rows.append((row_no, task_id, record.get(history.HISTORY_COLUMN, "")))

    if not tasks:
        raise AppError("INVALID_CSV", f"文件「{name}」没有任务数据（只有表头）。")

    warnings: list[str] = []
    if has_history_col:
        parsed_history = history.parse_history_rows(history_rows, tasks, name)
    else:
        parsed_history = history.empty_history()
        warnings.append(
            "任务表只有六列，按无历史任务表载入：无法还原旧的否决和暂缓记录；旧提醒只能来自带第七列的任务表。"
        )

    return {
        "filename": name,
        "has_bom": has_bom,
        "columns": header,
        "tasks": tasks,
        "history": parsed_history,
        "has_history": has_history_col,
        "warnings": warnings,
    }


def parse_chat_file(raw: bytes, filename: str | None, max_bytes: int) -> dict:
    name = validate_filename(filename)
    text, has_bom = decode_csv_bytes(raw, name, max_bytes)
    rows = _read_rows(text, name)
    header = [str(c).strip() for c in rows[0]]
    _check_header(header, list(history.CHAT_FIELDS), name, "聊天")

    records: list[dict] = []
    by_id: dict[str, tuple[dict, int]] = {}
    duplicate_count = 0
    raw_record_count = 0

    for row_no, row in enumerate(rows[1:], start=2):
        if not any(str(cell).strip() for cell in row):
            continue
        if len(row) != len(history.CHAT_FIELDS):
            raise AppError(
                "INVALID_CSV",
                f"文件「{name}」第 {row_no} 行有 {len(row)} 列，应为 {len(history.CHAT_FIELDS)} 列。",
            )
        record = {history.CHAT_FIELDS[i]: row[i] for i in range(len(history.CHAT_FIELDS))}
        if not record["编号"].strip():
            raise AppError("INVALID_CSV", f"文件「{name}」第 {row_no} 行「编号」为空。")
        raw_record_count += 1
        key = record["编号"]
        if key in by_id:
            prev_record, prev_row = by_id[key]
            same = all(
                history.normalize_newlines(prev_record.get(f, "")) == history.normalize_newlines(record.get(f, ""))
                for f in history.CHAT_FIELDS
            )
            if same:
                duplicate_count += 1
                continue
            raise AppError(
                "CONFLICTING_CHAT_RECORD",
                f"文件「{name}」中编号 {key} 出现多条内容不同的记录（第 {prev_row} 行和第 {row_no} 行）。请先确认保留哪一条，不要上传互相矛盾的记录。",
            )
        by_id[key] = (record, row_no)
        records.append(record)

    if not records:
        raise AppError("INVALID_CSV", f"文件「{name}」没有聊天记录（只有表头）。")

    return {
        "filename": name,
        "has_bom": has_bom,
        "columns": header,
        "records": records,
        "duplicate_count": duplicate_count,
        "raw_record_count": raw_record_count,
    }
