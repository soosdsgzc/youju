"""Account contracts. Passwords are write-only and never serialized into responses."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.schemas.connections import ReceiptId, SourceId

AccountId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Name = Annotated[str, Field(min_length=1, max_length=32, pattern=r"^[^\x00-\x1f\x7f]+$")]
Password = Annotated[SecretStr, Field(min_length=1, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Login(Input):
    username: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,39}$")
    password: Password

    @field_validator("username")
    @classmethod
    def lowercase(cls, value: str) -> str:
        return value.lower()


class Setup(Login):
    name: Name

    @field_validator("name")
    @classmethod
    def trim(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("empty name")
        return value.strip()


class ChangePassword(Input):
    current_password: Password
    password: Password


class Target(Input):
    id: AccountId
    version: int = Field(ge=1, le=2**53 - 1)


class Permissions(Input):
    sources: list[SourceId] = Field(default_factory=list, max_length=1000)
    batches: list[ReceiptId] = Field(default_factory=list, max_length=5000)
    can_analyze: bool = False


class CreateMember(Setup):
    access: Permissions = Field(default_factory=Permissions)


class EditMember(Target):
    access: Permissions


class SwitchMember(Target):
    enabled: bool


class ResetMember(Target):
    password: Password


class BatchGrant(Target):
    allow: bool


class BatchAccessRequest(Input):
    receipt_id: ReceiptId
    changes: list[BatchGrant] = Field(default_factory=list, max_length=500)

    @field_validator("changes")
    @classmethod
    def different_members(cls, changes):
        if len({item.id for item in changes}) != len(changes):
            raise ValueError("duplicate member")
        return changes


class BatchViewer(Target):
    name: str
    username: str
    enabled: bool
    via: Literal["source", "batch", "none"]


class BatchAccess(BaseModel):
    members: list[BatchViewer]
    updated: int


class User(BaseModel):
    id: AccountId
    username: str
    name: str
    role: Literal["admin", "member"]
    must_change: bool
    can_analyze: bool
    visit: str


class Session(BaseModel):
    setup_required: bool
    user: User | None


class Member(BaseModel):
    id: AccountId
    version: int
    name: str
    username: str
    enabled: bool
    must_change: bool
    temporary_expired: bool
    access: Permissions
    last_login: int | None


class SourceOption(BaseModel):
    source_id: SourceId
    name: str
    enabled: bool


class BatchOption(BaseModel):
    receipt_id: ReceiptId
    source_id: SourceId
    project: str
    batch_id: str
    received_at: str
    sample: bool
    task_count: int
    message_count: int


class Directory(BaseModel):
    members: list[Member]
    sources: list[SourceOption]
    batches: list[BatchOption]
