"""Local per-batch conversation journals, separate from task revisions and exports."""

from __future__ import annotations

import fcntl
import json
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app.core.errors import AppError
from app.services.answers import STATE, answer
from app.services.workspace import build_preview, check_revision
from app.services.workspace_store import WORKSPACE_ID_RE, WorkspaceStore


def stamp():
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def activity(workspace, text, entry=None):
    """Persist a receipt in the same atomic snapshot as its business transaction."""
    entry = entry or {}
    workspace["current"].setdefault("activity", []).append(
        {
            "at": stamp(),
            "revision": workspace["revision"],
            "text": text,
            "evidence_ids": list(entry.get("evidence_ids") or []),
        }
    )


def decision_note(workspace, decision, action):
    label = "已撤销" if action == "undo" else STATE.get(decision.get("state"), "已处理")
    task_id = decision.get("task_id", "")
    detail = decision.get("final_summary") or decision.get("summary", "")
    text = f"{label} · " + (detail if detail.startswith(task_id) else f"{task_id} {detail}")
    if action in ("defer", "modify", "reject") and decision.get("reason"):
        text += " · " + decision["reason"]
    activity(workspace, text, decision)


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("version") == 1:
            return data
    except (ValueError, RecursionError, OSError):
        pass
    raise AppError("CONVERSATION_CORRUPT", "对话记录无法读取。请保留本机文件，稍后重新载入。", 500)


def summary(workspace, at, archived=False):
    chat = workspace.get("chat") or {}
    current = workspace["current"]
    batch = workspace.get("batch_seq", 1)
    links = workspace.get("company_sources") or []
    active = [link for link in links if link.get("batch_seq", 1) == batch]
    return {
        "workspace_id": workspace["workspace_id"],
        "batch_seq": batch,
        "title": (chat.get("filename") or workspace["task_table"]["filename"]),
        "table": workspace["task_table"]["filename"],
        "project": links[0]["project"] if links else "",
        "references": list(dict.fromkeys(x["reference"] for x in active)),
        "has_chat": bool(chat),
        "exported": (current.get("exported") or {}).get("snapshot_revision")
        == workspace.get("revision"),
        "practice": bool(workspace.get("practice")),
        "archived": archived,
        "updated_at": at,
        "analyzed": bool(current.get("analysis")),
        "pending": sum(d.get("state") == "pending" for d in current["decisions"]),
    }


def list_conversations(store):
    rows, unreadable = [], 0
    for path in store.workspaces_dir.glob("ws_*.json"):
        if not WORKSPACE_ID_RE.fullmatch(path.stem):
            continue
        try:
            w = store.load(path.stem)
            journal = Journal(store, path.stem, w.get("batch_seq", 1))
            at = max(w["updated_at"], journal.read(w).get("updated_at", ""))
            rows.append(summary(w, at))
            rows.extend(w.get("archives", []))
        except AppError as exc:
            if exc.code != "WORKSPACE_NOT_FOUND":
                unreadable += 1
        except (KeyError, TypeError, ValueError):
            unreadable += 1
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    return {"entries": rows, "unreadable": unreadable}


def archive_preview(preview: dict, data: dict) -> dict:
    """Only retain the messages cited by this batch. Original counts stay in files."""
    refs: set[str] = set()

    def collect(value):
        if isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            refs.update(value.get("evidence_ids") or [])
            for child in value.values():
                collect(child)

    for name in (
        "activity",
        "decisions",
        "risks",
        "actions",
        "items",
        "unchanged",
        "action_suggestions",
    ):
        collect([entry for entry in preview[name] if entry.get("origin") != "history"])
    collect(data.get("opening"))
    collect(data["turns"])
    keys = preview["evidence_keys"]
    preview["chats"] = [row for row in preview["chats"] if keys.get(row["编号"], row["编号"]) in refs]
    preview["history"]["quotes"] = {
        key: quote for key, quote in preview["history"]["quotes"].items() if key in refs
    }
    # A correction includes old and new raw rows. Archives only render the final decisions.
    preview["changed_records"] = []
    return preview


class Journal:
    """The model holds the workspace lock. Never wait on that lock to ask a question.

    Lock order for commits is workspace -> journal. Question writers take only
    the journal lock and read the last complete atomic workspace snapshot.
    """

    def __init__(self, store: WorkspaceStore, workspace_id: str, seq: int):
        store.path_for(workspace_id)
        if not isinstance(seq, int) or seq <= 0:
            raise AppError("BATCH_NOT_FOUND", "没有找到该批对话。", 404)
        self.store = store
        self.workspace_id, self.seq = workspace_id, seq
        self.batch_id = f"{workspace_id}-b{seq}"
        self.path = store.data_dir / "conversations" / workspace_id / f"{seq}.json"

    @classmethod
    def current(cls, store, w):
        return cls(store, w["workspace_id"], w.get("batch_seq", 1))

    @property
    def archive(self) -> Path:
        return self.path.with_suffix(".archive.json")

    def read(self, workspace=None):
        if not self.path.exists():
            return {"version": 1, "batch_id": self.batch_id, "turns": [], "steps": [], "question": ""}
        data = _read(self.path)
        if data.get("batch_id") != self.batch_id or not all(
            isinstance(data.get(key), list) for key in ("turns", "steps")
        ):
            raise AppError("CONVERSATION_CORRUPT", "这批对话记录无法读取，请保留本机文件。", 500)
        if not data["steps"] or data["steps"][-1]["stage"] != "ready":
            # A crash after the business commit may precede publication of the journal.
            # Recover the frozen answers, never reconstruct them from later decisions.
            w = workspace or self.store.load(self.workspace_id)
            if w["batch_id"] == self.batch_id and w["current"].get("initial_dialogue"):
                return w["current"]["initial_dialogue"]
        return data

    @contextmanager
    def edit(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.with_suffix(".lock").open("ab") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                data = self.read()
                yield data
                data["updated_at"] = stamp()
                self.store.atomic_json(self.path, data)
        except OSError as exc:
            raise AppError("STORAGE_ERROR", "无法保存对话，请检查本机存储空间和目录权限。", 500) from exc

    def view(self):
        w = self.store.load(self.workspace_id)
        if self.seq == w.get("batch_seq", 1):
            return self.read(w)
        if self.seq < w.get("batch_seq", 1) and self.archive.is_file():
            archive = _read(self.archive)
            if archive.get("preview", {}).get("batch_id") == self.batch_id:
                saved = archive.get("dialogue") or self.read(w)
                return {**saved, "archive": archive["preview"]}
        raise AppError("BATCH_NOT_FOUND", "该批没有保存可查阅的对话。", 404)

    def seed(self, w, question):
        """A sample is already reviewed. Do not manufacture live model events."""
        with self.edit() as data:
            data["question"] = question.strip()
            data["opening"] = answer(w, build_preview(w), data["question"])
            data["opening_revision"] = w["revision"]
            data["opening_at"] = stamp()

    def start(self, question):
        with self.edit() as data:
            data["question"] = question.strip()
            data["steps"].append({"stage": "reading", "at": stamp()})

    def mark(self, stage):
        with self.edit() as data:
            data["steps"].append({"stage": stage, "at": stamp()})

    @staticmethod
    def respond(data, w, preview):
        previous = data["question"]
        prior = data.get("opening")
        for turn in data["turns"]:
            if not turn.get("answer"):
                turn["answer"] = answer(w, preview, turn["question"], previous, prior)
                turn["revision"] = w["revision"]
                turn["answered_at"] = stamp()
            previous = turn["question"]
            prior = turn["answer"]

    def finish(self, w):
        with self.edit() as data:
            preview = build_preview(w)
            if data["question"]:
                data["opening"] = answer(w, preview, data["question"])
                data["opening_revision"] = w["revision"]
                data["opening_at"] = stamp()
            self.respond(data, w, preview)
            data["steps"].append({"stage": "ready", "at": stamp()})
            if data["turns"] or data["question"]:
                w["current"]["initial_dialogue"] = data
            self.store.save(w)

    def message(self, req):
        self.store.load(self.workspace_id)  # Check all grants before opening the journal.
        with self.edit() as data:
            w = self.store.load(self.workspace_id)
            if w["batch_id"] != self.batch_id:
                raise AppError("BATCH_ARCHIVED", "这一批已归档，只能回看。请打开最新对话。", 409)
            turn = next((t for t in data["turns"] if t["id"] == req.turn_id), None)
            if req.action == "withdraw":
                if turn and turn.get("answer"):
                    raise AppError("TURN_COMPLETED", "回答已经生成，请刷新查看。", 409)
                if turn:
                    data["turns"].remove(turn)
            elif turn:
                if turn["question"] != req.question:
                    raise AppError("TURN_CONFLICT", "这个问题编号已使用，请刷新。", 409)
            else:
                if not req.question:
                    raise AppError("EMPTY_QUESTION", "请输入想核对的问题。")
                completed = bool(w["current"].get("analysis"))
                # A queued message can arrive just after the analysis commits.
                just_finished = (
                    completed and req.revision + 1 == w["revision"] and not w["current"].get("activity")
                )
                if not just_finished:
                    check_revision(w, req.revision)
                if not completed and not (
                    self.store.write_in_progress(self.workspace_id) and w.get("chat")
                ):
                    raise AppError("ANALYSIS_REQUIRED", "请先开始核对，再继续追问。", 409)
                data["turns"].append({"id": req.turn_id, "question": req.question, "at": stamp()})
                if completed:
                    self.respond(data, w, build_preview(w))
        return data

    def advance(self, w, advance):
        with self.edit() as data:
            # Validate before publishing the archive or its index entry.
            before = build_preview(w)
            index = summary(w, stamp(), archived=True)
            self.respond(data, w, before)
            advance(w)
            self.store.atomic_json(
                self.archive,
                {
                    "version": 1,
                    "preview": archive_preview(before, data),
                    "dialogue": data,
                },
            )
            w.setdefault("archives", []).append(index)
            self.store.save(w)
