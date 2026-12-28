"""Local identities. One immutable owner retains the original workspace directory."""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from pydantic import SecretStr

from app.core.audit import audit
from app.core.errors import AppError
from app.schemas.accounts import (
    BatchAccessRequest,
    ChangePassword,
    CreateMember,
    EditMember,
    Login,
    Member,
    Permissions,
    ResetMember,
    Setup,
    SwitchMember,
    User,
)
from app.services import connections

COOKIE = "youju_session"
LIFETIME = 8 * 3600
IDLE = 30 * 60
TEMPORARY = 24 * 3600
HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','member')), enabled INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1, temporary_until INTEGER, access TEXT NOT NULL, last_login INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS one_admin ON accounts(role) WHERE role='admin';
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
    visit TEXT NOT NULL, issued INTEGER NOT NULL, touched INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS by_account ON sessions(account_id);
CREATE TABLE IF NOT EXISTS failures (subject TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_time ON failures(at);
"""


def _now():
    return int(time.time())


@contextmanager
def database(root: Path, *, write=False):
    folder = root / "identity"
    path = folder / "accounts.sqlite3"
    initialized = root / ".accounts-initialized"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or path.is_symlink() or initialized.is_symlink():
            raise OSError("unsafe identity path")
        if initialized.exists() and not path.is_file():
            raise OSError("account store missing")
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            if path.stat().st_mode & 0o077:
                path.chmod(0o600)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if (
                initialized.exists()
                and not db.execute("SELECT 1 FROM accounts WHERE role='admin'").fetchone()
            ):
                raise OSError("owner missing")
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise AppError(
            "IDENTITY_STORE", "账号库暂时不可用，请检查本机数据目录或恢复完整备份。", 503
        ) from exc


@dataclass(frozen=True)
class Actor:
    user: User
    sources: frozenset[str]
    batches: frozenset[str]

    @property
    def admin(self) -> bool:
        return self.user.role == "admin"

    @property
    def member_id(self) -> str | None:
        return None if self.admin else self.user.id

    def allows(self, source_id: str | None, receipt_id: str | None) -> bool:
        return self.admin or source_id in self.sources or receipt_id in self.batches


def _actor(row, visit: str) -> Actor:
    access = Permissions.model_validate_json(row["access"])
    user = User(
        id=row["id"],
        name=row["name"],
        username=row["username"],
        role=row["role"],
        must_change=row["temporary_until"] is not None,
        visit=visit,
        can_analyze=row["role"] == "admin" or access.can_analyze,
    )
    return Actor(user, frozenset(access.sources), frozenset(access.batches))


def _member(row) -> Member:
    until = row["temporary_until"]
    return Member(
        id=row["id"],
        username=row["username"],
        name=row["name"],
        version=row["version"],
        enabled=bool(row["enabled"]),
        must_change=until is not None,
        temporary_expired=until is not None and until <= _now(),
        last_login=row["last_login"],
        access=Permissions.model_validate_json(row["access"]),
    )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _hash(password: SecretStr) -> str:
    value = password.get_secret_value()
    if len(value.strip()) < 12 or len(value) > 128 or len(set(value)) < 4:
        raise AppError("WEAK_PASSWORD", "密码需 12 至 128 个字符，至少包含 4 个不同的字符。")
    return HASHER.hash(value)


@lru_cache(maxsize=1)
def _dummy() -> str:
    return HASHER.hash(secrets.token_urlsafe(32))


def _verify(encoded: str, value: SecretStr) -> bool:
    try:
        return HASHER.verify(encoded, value.get_secret_value())
    except VerificationError:
        return False


def _issue(db, account_id: str) -> tuple[User, str]:
    now = _now()
    db.execute("DELETE FROM sessions WHERE issued<=? OR touched<=?", (now - LIFETIME, now - IDLE))
    db.execute("UPDATE accounts SET last_login=? WHERE id=?", (now, account_id))
    token, visit = secrets.token_urlsafe(32), secrets.token_hex(12)
    db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (_digest(token), account_id, visit, now, now))
    row = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
    return _actor(row, visit).user, token


def _session(db, token: str):
    if not re.fullmatch("[a-zA-Z0-9_-]{43}", token):
        return None
    now = _now()
    return db.execute(
        """
        SELECT a.*,s.visit FROM sessions s JOIN accounts a ON s.account_id=a.id
        WHERE s.digest=? AND s.issued>? AND s.touched>? AND a.enabled=1
        AND (a.temporary_until IS NULL OR a.temporary_until>?)""",
        (_digest(token), now - LIFETIME, now - IDLE, now),
    ).fetchone()


def inspect_session(root: Path, token: str, *, touch=False):
    # Status polling must never keep an unattended browser signed in.
    with database(root, write=touch) as db:
        row = _session(db, token)
        if not row:
            return None, not db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone()
        if touch:
            db.execute("UPDATE sessions SET touched=? WHERE digest=?", (_now(), _digest(token)))
        return _actor(row, row["visit"]), False


def expired():
    return AppError("SESSION_EXPIRED", "登录已失效，请重新登录。", 401)


def _insert(db, req: Setup, access: Permissions, *, owner=False):
    uid = secrets.token_hex(16)
    if db.execute("SELECT 1 FROM accounts WHERE username=?", (req.username,)).fetchone():
        raise AppError("USERNAME_TAKEN", "这个登录名已被使用，请换一个。", 409)
    db.execute(
        """INSERT INTO accounts(id, username, name, password_hash, role, temporary_until, access)
                VALUES (?,?,?,?,?,?,?)""",
        (
            uid,
            req.username,
            req.name,
            _hash(req.password),
            "admin" if owner else "member",
            None if owner else _now() + TEMPORARY,
            access.model_dump_json(),
        ),
    )
    return uid


def setup(root: Path, req: Setup):
    with database(root, write=True) as db:
        if db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            raise AppError("ALREADY_CONFIGURED", "管理员已经创建，请直接登录。", 409)
        uid = _insert(db, req, Permissions(can_analyze=True), owner=True)
        result = _issue(db, uid)
    # A lost or incomplete database must not silently re-enable first-run takeover.
    try:
        (root / ".accounts-initialized").touch(mode=0o600)
    except OSError as exc:
        raise AppError("IDENTITY_STORE", "管理员已创建，请检查数据目录权限后再登录。", 503) from exc
    audit(root, "admin_created", actor_id=uid)
    return result


def _limit(db, subject: str):
    now = _now()
    db.execute("DELETE FROM failures WHERE at<=?", (now - 300,))
    number, all_failures = db.execute(
        "SELECT COUNT(CASE WHEN subject=? THEN 1 END),COUNT(*) FROM failures", (subject,)
    ).fetchone()
    if number >= 8 or all_failures >= 80:
        raise AppError("TRY_LATER", "尝试过于频繁，请 5 分钟后再试。", 429)


def login(root: Path, req: Login):
    with database(root, write=True) as db:
        subject = _digest(req.username)
        _limit(db, subject)
        row = db.execute("SELECT * FROM accounts WHERE username=?", (req.username,)).fetchone()
        if _verify(row["password_hash"] if row else _dummy(), req.password) and row and row["enabled"]:
            if row["temporary_until"] is not None and row["temporary_until"] <= _now():
                raise AppError("TEMPORARY_EXPIRED", "临时密码已过期，请联系管理员重设。", 403)
            db.execute("DELETE FROM failures WHERE subject=?", (subject,))
            return _issue(db, row["id"])
        db.execute("INSERT INTO failures VALUES (?,?)", (subject, _now()))
    raise AppError("LOGIN_FAILED", "登录名或密码不正确，或账号已停用。", 401)


def logout(root: Path, token: str):
    with database(root, write=True) as db:
        db.execute("DELETE FROM sessions WHERE digest=?", (_digest(token),))


def change(root: Path, token: str, req: ChangePassword):
    with database(root, write=True) as db:
        row = _session(db, token)
        if not row:
            raise expired()
        subject = _digest(row["username"])
        _limit(db, subject)
        if _verify(row["password_hash"], req.current_password):
            if req.current_password.get_secret_value() == req.password.get_secret_value():
                raise AppError("PASSWORD_REUSE", "请设置与当前密码不同的新密码。")
            db.execute(
                """UPDATE accounts SET password_hash=?, temporary_until=NULL,
                       version=version+1 WHERE id=?""",
                (_hash(req.password), row["id"]),
            )
            db.execute("DELETE FROM sessions WHERE account_id=?", (row["id"],))
            db.execute("DELETE FROM failures WHERE subject=?", (subject,))
            audit(root, "password_changed", actor_id=row["id"])
            return _issue(db, row["id"])
        db.execute("INSERT INTO failures VALUES (?,?)", (subject, _now()))
    raise AppError("PASSWORD_INCORRECT", "当前密码不正确，请重新输入。", 400)


def _options(root: Path):
    if not (root / "connections").exists():
        return [], []
    with connections.database(root) as db:
        sources = [
            dict(r)
            for r in db.execute("SELECT id AS source_id,name,enabled FROM sources ORDER BY rowid DESC")
        ]
        batches = [
            dict(r)
            for r in db.execute("""SELECT id AS receipt_id,source_id,project,batch_id,received_at,
                sample,task_count,message_count FROM batches ORDER BY seq DESC""")
        ]
    return sources, batches


def directory(root: Path):
    with database(root) as db:
        members = [
            _member(r)
            for r in db.execute("SELECT * FROM accounts WHERE role='member' ORDER BY rowid DESC")
        ]
    sources, batches = _options(root)
    return {"members": members, "sources": sources, "batches": batches}


def batch_access(root: Path, token: str, req: BatchAccessRequest):
    """Only edit explicit grants for this receipt. Never change a source or model permission."""
    with connections.database(root) as inbox:
        batch = inbox.execute("SELECT source_id FROM batches WHERE id=?", (req.receipt_id,)).fetchone()
    if not batch:
        raise AppError("BATCH_UNKNOWN", "未找到这批资料，请刷新企业资料。", 404)
    sid = batch["source_id"]
    edits = {item.id: item for item in req.changes}
    viewers, changed = [], []
    with database(root, write=bool(edits)) as db:
        actor = _session(db, token)
        if not actor or actor["role"] != "admin":
            raise expired()
        rows = db.execute(
            "SELECT id,version,name,username,enabled,access FROM accounts WHERE role='member' ORDER BY rowid DESC"
        ).fetchall()
        for row in rows:
            uid, version = row["id"], row["version"]
            access = Permissions.model_validate_json(row["access"])
            inherited = sid in access.sources
            allowed = req.receipt_id in access.batches
            edit = edits.pop(uid, None)
            if edit:
                if version != edit.version:
                    raise AppError(
                        "MEMBER_CHANGED", "成员权限已更新，本次未保存。请刷新后重新选择。", 409
                    )
                if inherited:
                    raise AppError("SOURCE_GRANT", "该成员已获整个来源的权限，请在管理台调整。", 409)
                if edit.allow and not row["enabled"]:
                    raise AppError("MEMBER_DISABLED", "不能向已停用的账号新增授权。", 409)
                if edit.allow != allowed:
                    if edit.allow:
                        if len(access.batches) >= 5000:
                            raise AppError(
                                "GRANT_LIMIT", "此成员的单批授权已达上限，请先整理权限。", 409
                            )
                        access.batches.append(req.receipt_id)
                    else:
                        access.batches.remove(req.receipt_id)
                    allowed = edit.allow
                    version += 1
                    db.execute(
                        "UPDATE accounts SET access=?,version=? WHERE id=?",
                        (access.model_dump_json(), version, uid),
                    )
                    db.execute("DELETE FROM sessions WHERE account_id=?", (uid,))
                    changed.append((uid, allowed, version))
            viewers.append(
                {
                    "id": uid,
                    "version": version,
                    "name": row["name"],
                    "username": row["username"],
                    "enabled": bool(row["enabled"]),
                    "via": "source" if inherited else "batch" if allowed else "none",
                }
            )
        if edits:
            raise AppError("MEMBER_UNKNOWN", "成员名单有变化，本次未保存。请刷新后重新选择。", 409)
    for uid, allowed, version in changed:
        audit(
            root,
            "batch_granted" if allowed else "batch_revoked",
            actor_id=actor["id"],
            target_id=uid,
            receipt_id=req.receipt_id,
            version=version,
        )
    return {"members": viewers, "updated": len(changed)}


def _valid_access(root, access):
    if not access.sources and not access.batches:
        return access
    sources, batches = _options(root)
    granted = set(access.sources)
    lookup = {b["receipt_id"]: b["source_id"] for b in batches}
    if granted - {s["source_id"] for s in sources} or set(access.batches) - lookup.keys():
        raise AppError("GRANT_UNKNOWN", "部分资料已不存在，请先刷新管理台。", 409)
    # Never leave hidden individual grants behind a full-source checkbox.
    return Permissions(
        sources=sorted(granted),
        batches=sorted({bid for bid in access.batches if lookup[bid] not in granted}),
        can_analyze=access.can_analyze,
    )


def manage(root: Path, token: str, req: CreateMember | EditMember | SwitchMember | ResetMember):
    access = _valid_access(root, req.access) if isinstance(req, (CreateMember, EditMember)) else None
    with database(root, write=True) as db:
        actor = _session(db, token)
        if not actor or actor["role"] != "admin":
            raise expired()
        if isinstance(req, CreateMember):
            uid = _insert(db, req, access)
            event = "member_created"
        else:
            uid = req.id
            row = db.execute("SELECT * FROM accounts WHERE id=? AND role='member'", (uid,)).fetchone()
            if not row:
                raise AppError("MEMBER_UNKNOWN", "请选择一个成员账号。", 404)
            if row["version"] != req.version:
                raise AppError("MEMBER_CHANGED", "成员资料已更新，请刷新后重试。", 409)
            if isinstance(req, EditMember):
                db.execute("UPDATE accounts SET access=? WHERE id=?", (access.model_dump_json(), uid))
                event = "member_permissions"
            elif isinstance(req, SwitchMember):
                db.execute("UPDATE accounts SET enabled=? WHERE id=?", (req.enabled, uid))
                event = "member_enabled" if req.enabled else "member_disabled"
            else:
                if _verify(row["password_hash"], req.password):
                    raise AppError("PASSWORD_REUSE", "请使用新的临时密码。")
                db.execute(
                    "UPDATE accounts SET password_hash=?,temporary_until=? WHERE id=?",
                    (_hash(req.password), _now() + TEMPORARY, uid),
                )
                db.execute("DELETE FROM failures WHERE subject=?", (_digest(row["username"]),))
                event = "member_reset"
            db.execute("DELETE FROM sessions WHERE account_id=?", (uid,))
            db.execute("UPDATE accounts SET version=version+1 WHERE id=?", (uid,))
        result = _member(db.execute("SELECT * FROM accounts WHERE id=?", (uid,)).fetchone())
    audit(
        root,
        event,
        actor_id=actor["id"],
        target_id=uid,
        version=result.version,
        sources=len(result.access.sources),
        batches=len(result.access.batches),
        can_analyze=result.access.can_analyze,
    )
    return result
