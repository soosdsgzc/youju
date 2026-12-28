from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.audit import now_iso
from app.core.errors import AppError

SCHEMA_VERSION = 1
WORKSPACE_ID_RE = re.compile(r"^ws_[a-z0-9]{8,32}$")


class WorkspaceStore:
    """本地工作区持久化：data/workspaces/{id}.json，原子写入。"""

    def __init__(self, data_dir: Path | str, *, actor=None):
        self.actor = actor
        self.data_dir = Path(data_dir)
        self.workspaces_dir = self.data_dir / "workspaces"

    def new_id(self) -> str:
        return "ws_" + uuid.uuid4().hex[:12]

    def path_for(self, workspace_id: str) -> Path:
        if not isinstance(workspace_id, str) or not WORKSPACE_ID_RE.fullmatch(workspace_id):
            raise AppError("WORKSPACE_NOT_FOUND", "找不到这个工作区，可能编号不正确。", 404)
        return self.workspaces_dir / f"{workspace_id}.json"

    @contextmanager
    def writing(self, workspace_id: str) -> Iterator[dict]:
        """同一工作区从读取到保存只许可一个写者，包括等待模型期间。

        数据文件会被原子替换，所以对独立文件加锁。文件关闭或进程退出即释放；
        不删除锁文件，避免新旧写者锁住不同的 inode。读取仍可获得最近一次完整快照。
        """
        path = self.path_for(workspace_id)
        if not path.is_file():
            raise AppError("WORKSPACE_NOT_FOUND", "找不到工作区，请检查工作区地址。", 404)
        try:
            if self.actor:
                self.load(workspace_id)  # Check grants before disclosing lock state.
            lock = path.with_suffix(".lock").open("ab")
        except OSError as exc:
            raise AppError("STORAGE_ERROR", "无法锁定本地工作区，请检查目录写入权限。", 500) from exc
        with lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise AppError(
                    "WORKSPACE_BUSY",
                    "这个工作区正在处理上一次操作。本次没有重复提交，请稍后刷新工作区。",
                    409,
                ) from exc
            yield self.load(workspace_id)

    def write_in_progress(self, workspace_id: str) -> bool:
        path = self.path_for(workspace_id).with_suffix(".lock")
        try:
            with path.open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except FileNotFoundError:
            return False
        except BlockingIOError:
            return True
        except OSError as exc:
            raise AppError("STORAGE_ERROR", "无法读取工作区的处理状态。", 500) from exc
        return False

    def save(self, workspace: dict) -> None:
        path = self.path_for(workspace.get("workspace_id", ""))
        workspace["updated_at"] = now_iso()
        self.atomic_json(path, {"schema_version": SCHEMA_VERSION, "workspace": workspace})

    @staticmethod
    def atomic_json(path: Path, payload: dict) -> None:
        tmp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as f:
                tmp = Path(f.name)
                json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            try:
                dir_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        except (OSError, ValueError, TypeError) as exc:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            raise AppError("STORAGE_ERROR", "本地保存失败，请检查数据和磁盘空间后重试。", 500) from exc

    def load(self, workspace_id: str) -> dict:
        path = self.path_for(workspace_id)
        if not path.is_file():
            raise AppError(
                "WORKSPACE_NOT_FOUND",
                f"找不到工作区 {workspace_id}，可能尚未导入或使用了不同的数据目录。",
                404,
            )
        try:
            with open(path, encoding="utf-8") as f:
                payload = json.load(f)
        except (OSError, ValueError, RecursionError):
            raise AppError(
                "WORKSPACE_CORRUPT", "工作区数据文件损坏，无法读取。请保留 data 目录文件再排查。", 500
            )
        if (
            not isinstance(payload, dict)
            or payload.get("schema_version") != SCHEMA_VERSION
            or not isinstance(payload.get("workspace"), dict)
        ):
            raise AppError("WORKSPACE_CORRUPT", "工作区数据格式或版本不受支持，无法读取。", 500)
        workspace = payload["workspace"]
        if (
            workspace.get("workspace_id") != workspace_id
            or not isinstance(workspace.get("revision"), int)
            or not isinstance(workspace.get("task_table"), dict)
            or not isinstance(workspace["task_table"].get("tasks"), list)
            or not isinstance(workspace.get("current"), dict)
            or not isinstance(workspace.get("history"), dict)
            or not isinstance(workspace.get("metrics", {}), dict)
        ):
            raise AppError("WORKSPACE_CORRUPT", "工作区数据缺少必要字段，无法读取。", 500)
        if self.actor and not all(
            self.actor.allows(link.get("source_id"), link.get("receipt_id"))
            for link in workspace.get("company_sources", [])
        ):
            raise AppError("WORKSPACE_NOT_FOUND", f"找不到工作区 {workspace_id}，可能尚未导入或使用了不同的数据目录。", 404)
        # 向前兼容早期工作区：补齐后续迭代新增的结构，不改变已有业务内容。
        current = workspace["current"]
        for key, default in (
            ("actions", []),
            ("action_suggestions", []),
            ("deferred_corrections", []),
            ("merges", []),
            ("regroup_records", []),
            ("corrections", []),
            ("evidence_keys", {}),
            ("analyzed_ids", []),
        ):
            current.setdefault(key, default)
        hist = workspace["history"]
        for key, default in (
            ("actions", []),
            ("deferred_corrections", []),
            ("regroup_records", []),
            ("quotes", {}),
            ("seen", {}),
        ):
            hist.setdefault(key, default)
        workspace.setdefault("metrics", {"analysis_runs": [], "batches": [], "effort": []})
        for key, default in (("analysis_runs", []), ("batches", []), ("effort", [])):
            workspace["metrics"].setdefault(key, default)
        return workspace
