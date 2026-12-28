"""Local inbox for scoped, push-only integrations. No network, model or task writes here."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from app.core.audit import audit, now_iso
from app.core.config import PROJECT_DIR
from app.core.errors import AppError
from app.schemas.connections import (
    Delivery,
    InboxPage,
    Message,
    NewSource,
    SwitchSource,
    Task,
)
from app.services import csv_io, history


@contextmanager
def database(root: Path, *, write=False):
    folder = root / "connections"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        index = folder / "inbox.sqlite3"
        if index.is_symlink() or folder.is_symlink():
            raise AppError("INBOX_STORAGE", "接入目录和索引需要使用本机普通文件。", 503)
        with closing(sqlite3.connect(index, timeout=5)) as db, db:
            if index.stat().st_mode & 0o077:
                index.chmod(0o600)
            db.row_factory = sqlite3.Row
            db.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT PRIMARY KEY, name TEXT COLLATE NOCASE UNIQUE NOT NULL,
                    scope TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS batches (
                    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, source_id TEXT NOT NULL REFERENCES sources(id),
                    batch_id TEXT NOT NULL, project TEXT NOT NULL, payload TEXT NOT NULL, sample INTEGER NOT NULL,
                    received_at TEXT NOT NULL, task_count INTEGER NOT NULL, message_count INTEGER NOT NULL,
                    target TEXT, imported INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(source_id, batch_id, sample)
                );
                CREATE TABLE IF NOT EXISTS personal_imports (
                    account_id TEXT NOT NULL, receipt_id TEXT NOT NULL REFERENCES batches(id),
                    target TEXT NOT NULL, imported INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(account_id,receipt_id)
                );
                CREATE TABLE IF NOT EXISTS workspace_receipts (
                    account_id TEXT NOT NULL, target TEXT NOT NULL, receipt_id TEXT NOT NULL REFERENCES batches(id),
                    PRIMARY KEY(account_id,target,receipt_id)
                );
                CREATE INDEX IF NOT EXISTS inbox_sources ON batches(source_id, sample, seq);
            """)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise AppError("INBOX_STORAGE", "无法读写本机企业资料，请检查磁盘空间和目录权限。", 503) from exc


def _source(db, source_id):
    source = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if not source:
        raise AppError("SOURCE_UNKNOWN", "未找到这个来源，请刷新后再试。", 404)
    return source


def create_source(root: Path, req: NewSource) -> dict:
    name = req.name.strip()
    if not name:
        raise AppError("SOURCE_NAME", "请填写资料来源的名称。")
    sid = secrets.token_hex(8)
    with database(root, write=True) as db:
        if db.execute("SELECT 1 FROM sources WHERE name=?", (name,)).fetchone():
            raise AppError("SOURCE_EXISTS", "已存在同名来源，请在接入管理里查看。", 409)
        db.execute("INSERT INTO sources (id,name,scope) VALUES (?,?,?)", (sid, name, req.scope))
        # The only secret lives outside the web root, in a private, ignored .env per source.
        directory = root / "connections" / sid
        directory.mkdir(mode=0o700)
        fd = os.open(directory / ".env", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as out:
            out.write(f"YOUJU_CONNECT_TOKEN={sid}.{secrets.token_urlsafe(32)}\n")
            out.flush()
            os.fsync(out.fileno())
    audit(root, "source_created", source_id=sid, scope=req.scope)
    return {"source_id": sid}


def switch_source(root: Path, req: SwitchSource) -> dict:
    with database(root, write=True) as db:
        row = _source(db, req.source_id)
        if req.version != row["version"]:
            raise AppError("SOURCE_CHANGED", "这个来源已在其他页面更新，请刷新后核实。", 409)
        db.execute(
            "UPDATE sources SET enabled=?,version=version+1 WHERE id=?", (req.enabled, req.source_id)
        )
    audit(root, "source_enabled" if req.enabled else "source_paused", source_id=req.source_id)
    return {"source_id": req.source_id}


def _secret(root: Path, sid: str) -> str:
    try:
        path = root / "connections" / sid / ".env"
        if (
            path.is_symlink()
            or path.parent.is_symlink()
            or path.parent.parent.is_symlink()
            or not path.is_file()
            or path.stat().st_mode & 0o077
        ):
            return ""
        text = path.read_text(encoding="ascii").strip()
        name, _, value = text.partition("=")
        if name == "YOUJU_CONNECT_TOKEN" and value.startswith(sid + "."):
            return value
    except (OSError, UnicodeError):
        pass
    return ""


def authenticate(root: Path, authorization: str) -> str:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and re.fullmatch(r"[a-f0-9]{16}\.[A-Za-z0-9_-]{43}", token):
        sid = token[:16]
        if secrets.compare_digest(_secret(root, sid), token):
            return sid
    raise AppError("SOURCE_AUTH", "接入凭据无效，请检查该来源的本机配置。", 401)


def _unique_keys(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("duplicate JSON field")
        record[key] = value
    return record


def decode(raw: bytes) -> Delivery:
    try:
        payload = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
        return Delivery.model_validate(payload)
    except ValidationError as exc:
        # Never reflect arbitrary keys, values, tokens or the original body in a response.
        first = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        allowed = set(Delivery.model_fields) | set(Task.model_fields) | set(Message.model_fields)
        location = ".".join(str(k) for k in first["loc"] if isinstance(k, int) or k in allowed)
        where = f"（{location}）" if location else ""
        raise AppError(
            "BATCH_FIELDS", f"资料字段不符合要求{where}。请检查必填项、长度和资料种类。"
        ) from None
    except (ValueError, RecursionError):
        raise AppError("BATCH_JSON", "请提交 UTF-8 JSON，字段名不可重复。") from None


def _csv(columns, rows):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(columns)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def parse(delivery: Delivery, limit: int, *, sample=False):
    """Map explicitly to the existing six/four columns and run the same business checks as manual CSV."""
    tasks = chat = None
    title = ("试收-" if sample else "") + delivery.project
    try:
        if delivery.tasks:
            raw = _csv(
                history.TASK_FIELDS,
                ((t.id, t.title, t.owner, t.status, t.due, t.acceptance) for t in delivery.tasks),
            )
            tasks = csv_io.parse_task_table(raw, title + "-任务表.csv", limit)
            tasks["warnings"] = ["已载入本批任务快照，不含此前的否决和暂缓记录。"]
        if delivery.messages:
            raw = _csv(
                history.CHAT_FIELDS, ((m.id, m.time, m.source, m.content) for m in delivery.messages)
            )
            chat = csv_io.parse_chat_file(raw, title + "-沟通记录.csv", limit)
    except AppError as exc:
        if exc.code == "FILE_TOO_LARGE":
            raise AppError("BATCH_TOO_LARGE", "单份资料超过上传限制，请分批提交。", 413) from None
        raise AppError("BATCH_ROWS", "请检查任务编号是否重复，同号沟通记录的内容是否一致。") from None
    return tasks, chat


def receive(settings, sid: str, delivery: Delivery) -> dict:
    # The public label must never be applied to company data just because someone reused its ID.
    sample = delivery.batch_id == "example-01"
    tasks, chat = parse(delivery, settings.max_upload_bytes, sample=sample)
    payload = delivery.model_dump_json()
    with database(settings.data_dir, write=True) as db:
        source = _source(db, sid)
        if not source["enabled"]:
            raise AppError("SOURCE_PAUSED", "来源已暂停，未接收资料。", 403)
        if (tasks and source["scope"] == "messages") or (chat and source["scope"] == "tasks"):
            raise AppError("SOURCE_SCOPE", "资料超出来源允许的种类，整批未接收。", 403)
        if sample and delivery != _public_example(source["scope"]):
            raise AppError("SAMPLE_RESERVED", "该批次号仅限原版公开样例，请使用正式批次号。")
        prev = db.execute(
            "SELECT id,payload FROM batches WHERE source_id=? AND batch_id=? AND sample=?",
            (sid, delivery.batch_id, sample),
        ).fetchone()
        if prev and prev["payload"] != payload:
            raise AppError(
                "BATCH_CONFLICT", "该批次已收到不同内容。请核实后换用新批次号，原资料未变。", 409
            )
        rid = prev["id"] if prev else uuid4().hex
        result = {
            "receipt_id": rid,
            "task_count": len(delivery.tasks),
            "message_count": len(chat["records"]) if chat else 0,
            "duplicate": bool(prev),
            "sample": sample,
        }
        if not prev:
            db.execute(
                """INSERT INTO batches
                (id,source_id,batch_id,project,payload,sample,received_at,task_count,message_count)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    rid,
                    sid,
                    delivery.batch_id,
                    delivery.project,
                    payload,
                    sample,
                    now_iso(),
                    result["task_count"],
                    result["message_count"],
                ),
            )
    if not prev:
        audit(settings.data_dir, "batch_received", source_id=sid, **result)
    return result


def _public_example(scope: str) -> Delivery:
    try:
        payload = json.loads((PROJECT_DIR / "scripts/connect/example.json").read_text(encoding="utf-8"))
        if scope != "both":
            payload.pop("tasks" if scope == "messages" else "messages")
        return Delivery.model_validate(payload)
    except (OSError, ValueError, KeyError):
        raise AppError("SAMPLE_UNAVAILABLE", "试收样例不可用，请检查本机接入包。", 503) from None


def sample_batch(settings, sid: str) -> dict:
    with database(settings.data_dir) as db:
        scope = _source(db, sid)["scope"]
    return receive(settings, sid, _public_example(scope))


def scoped_inbox(actor):
    # Reject a mixed workspace as soon as one of its receipts is no longer granted.
    # The remaining authorised receipt is still selectable in a fresh conversation.
    if not actor or actor.admin:
        return "WITH visible AS (SELECT * FROM batches) ", ()
    sql = """WITH allowed AS (
            SELECT id FROM batches WHERE source_id IN (SELECT value FROM json_each(?))
                                       OR id IN (SELECT value FROM json_each(?))
        ), hidden AS (
            SELECT target FROM workspace_receipts WHERE account_id=?
            AND receipt_id NOT IN (SELECT id FROM allowed)
        ), visible AS (
            SELECT b.seq,b.id,b.source_id,b.batch_id,b.project,b.task_count,b.message_count,
                   b.received_at,b.sample,p.target,coalesce(p.imported,0) AS imported
            FROM batches b JOIN allowed g ON g.id=b.id
            LEFT JOIN personal_imports p ON p.receipt_id=b.id AND p.account_id=?
                 AND p.target NOT IN (SELECT target FROM hidden)
        ) """
    return sql, (
        json.dumps(list(actor.sources)),
        json.dumps(list(actor.batches)),
        actor.member_id,
        actor.member_id,
    )


def inbox(root: Path, page: InboxPage, endpoint: str, actor) -> dict:
    if not actor.admin or page.count_only:
        endpoint = ""
    if not (root / "connections").exists():
        return {"sources": [], "pending": 0, "endpoint": endpoint, "batches": [], "before": None}
    with database(root) as db:
        visible, params = scoped_inbox(actor)
        pending = db.execute(
            visible + "SELECT COUNT(*) FROM visible WHERE imported=0", params
        ).fetchone()[0]
        if page.count_only:
            return {"sources": [], "pending": pending, "endpoint": "", "batches": [], "before": None}
        sources = (
            db.execute("""
            SELECT s.id AS source_id,s.name,s.scope,s.enabled,s.version,COUNT(b.seq) AS received,
                MAX(b.received_at) AS last_received
            FROM sources s LEFT JOIN batches b ON s.id=b.source_id AND b.sample=0
            GROUP BY s.id ORDER BY s.rowid DESC""").fetchall()
            if actor.admin
            else []
        )
        rows = db.execute(
            visible
            + """
            SELECT b.seq,b.id AS receipt_id,b.source_id,s.name,b.batch_id,b.project,b.task_count,
                   b.message_count,b.received_at,b.sample,
                   CASE WHEN b.imported THEN b.target END AS workspace_id
            FROM visible b JOIN sources s ON s.id=b.source_id
            WHERE (? IS NULL OR b.seq<?) AND instr(lower(b.project||' '||b.batch_id||' '||s.name), lower(?))>0
              AND (?='all' OR b.imported=?)
            ORDER BY b.seq DESC LIMIT 31""",
            (
                *params,
                page.before,
                page.before,
                page.query.strip(),
                page.status,
                int(page.status == "used"),
            ),
        ).fetchall()
    return {
        "sources": [dict(s) for s in sources],
        "pending": pending,
        "endpoint": endpoint,
        "batches": [dict(b) for b in rows[:30]],
        "before": rows[29]["seq"] if len(rows) > 30 else None,
    }
