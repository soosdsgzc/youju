"""Associate an inbox receipt with one workspace without overwriting any saved decisions."""

from __future__ import annotations

import fcntl
from contextlib import contextmanager

from app.core.audit import audit
from app.core.errors import AppError
from app.schemas.connections import OpenDelivery
from app.services import connections
from app.services.workspace import (
    attach_chat,
    build_preview,
    check_revision,
    make_workspace,
)


@contextmanager
def _assigning(root):
    # Held only while opening a receipt, never across model or network calls.
    try:
        folder = root / "connections"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        lockfile = folder / "assign.lock"
        if folder.is_symlink() or lockfile.is_symlink():
            raise AppError("INBOX_STORAGE", "请检查本机接入目录和锁文件。", 503)
        with lockfile.open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield
    except OSError as exc:
        raise AppError("INBOX_STORAGE", "无法保存接入资料，请检查本机存储。", 503) from exc


def _remember_target(root, rid, target, *, done=False, member_id=None, links=()):
    with connections.database(root, write=True) as db:
        if member_id:
            db.execute(
                """INSERT INTO personal_imports (account_id,receipt_id,target,imported)
                     VALUES (?,?,?,?) ON CONFLICT(account_id,receipt_id)
                     DO UPDATE SET target=excluded.target,imported=excluded.imported""",
                (member_id, rid, target, done),
            )
            db.executemany(
                "INSERT OR IGNORE INTO workspace_receipts VALUES (?,?,?)",
                [(member_id, target, link["receipt_id"]) for link in links],
            )
            return
        db.execute("UPDATE batches SET target=?,imported=? WHERE id=?", (target, done, rid))


def _existing(row, store):
    # The journaled target recovers a crash between the workspace rename and SQLite commit.
    target = row["target"]
    if not target:
        return None
    if store.path_for(target).is_file():
        try:
            w = store.load(target)
        except AppError as exc:
            if not store.actor or exc.code != "WORKSPACE_NOT_FOUND":
                raise
            # A partial import may have stopped after writing a now-restricted workspace.
            row.update(target=None, imported=False)
            return None
        if any(x["receipt_id"] == row["id"] for x in w.get("company_sources", [])):
            return w
    if row["imported"]:
        raise AppError("BATCH_LINK_BROKEN", "原对话无法恢复，请先检查本机数据。未重复导入。", 409)
    return None


def _attach(store, settings, row, req):
    payload = connections.decode(row["payload"].encode("utf-8"))
    tasks, chat = connections.parse(payload, settings.max_upload_bytes, sample=row["sample"])
    provenance = {
        "receipt_id": row["id"],
        "source_id": row["source_id"],
        "name": row["name"],
        "project": row["project"],
        "reference": row["batch_id"],
        "sample": bool(row["sample"]),
        "has_tasks": bool(tasks),
        "has_messages": bool(chat),
    }

    def save(w):
        provenance["batch_seq"] = w["batch_seq"]
        w.setdefault("company_sources", []).append(provenance)
        _remember_target(
            settings.data_dir,
            req.receipt_id,
            w["workspace_id"],
            member_id=store.actor.member_id if store.actor else None,
        )
        store.save(w)
        return w

    if tasks:
        if req.workspace_id or req.revision is not None:
            raise AppError("NEW_WORKSPACE_ONLY", "任务表只能在新对话中打开，原对话将保留。", 409)
        return save(make_workspace(store, tasks, chat))

    if not req.workspace_id or req.revision is None:
        raise AppError("TASK_TABLE_REQUIRED", "请先添加任务表，再选择这批沟通记录。", 400)
    with store.writing(req.workspace_id) as w:
        check_revision(w, req.revision)
        for link in w.get("company_sources", []):
            if link["project"] != row["project"] or link["sample"] != bool(row["sample"]):
                raise AppError("PROJECT_MISMATCH", "两份资料所属项目或试收状态不同，请核实来源。", 409)
        if w["current"]["analysis"]:
            raise AppError("CHAT_ALREADY_LOADED", "本批已核对。请先导出并继续下一批。", 409)
        attach_chat(w, chat)
        return save(w)


def open_delivery(store, settings, req: OpenDelivery) -> dict:
    root = settings.data_dir
    member_id = store.actor.member_id if store.actor else None
    with _assigning(root):
        with connections.database(root) as db:
            visible, params = connections.scoped_inbox(store.actor)
            row = db.execute(
                visible
                + """
                SELECT v.id,v.source_id,v.batch_id,v.project,v.sample,v.target,v.imported,s.name,b.payload
                FROM visible v JOIN sources s ON v.source_id=s.id JOIN batches b ON b.id=v.id
                WHERE v.id=?
                """,
                (*params, req.receipt_id),
            ).fetchone()
        if not row:
            raise AppError("BATCH_UNKNOWN", "未找到这批资料，请刷新后再试。", 404)
        row = dict(row)
        w = _existing(row, store)
        if w and req.workspace_id and req.workspace_id != w["workspace_id"]:
            raise AppError("BATCH_IN_USE", "这批资料已加入另一个对话，请刷新收件列表。", 409)
        if not w:
            w = _attach(store, settings, row, req)
        if not row["imported"]:
            _remember_target(
                root,
                req.receipt_id,
                w["workspace_id"],
                done=True,
                member_id=member_id,
                links=w["company_sources"],
            )
            audit(
                root,
                "batch_opened",
                actor_id=member_id,
                source_id=row["source_id"],
                receipt_id=req.receipt_id,
                workspace_id=w["workspace_id"],
                revision=w["revision"],
            )
    preview = build_preview(w)
    preview["write_in_progress"] = store.write_in_progress(w["workspace_id"])
    return preview
