"""External delivery contract and local operator requests. No client-supplied file names or URLs."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


Name = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[^/\\:*?<>|\x00-\x1f\x7f]+$")]
BatchId = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
RowId = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^[^\s\x00-\x1f\x7f]+$")]
Scope = Literal["both", "tasks", "messages"]
SourceId = Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")]
ReceiptId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Text = Annotated[str, Field(max_length=8000, pattern=r"^[^\x00]*$")]


class Task(_Input):
    id: RowId
    title: Text
    owner: Text
    status: Text
    due: Text
    acceptance: Text


class Message(_Input):
    id: RowId
    time: Text
    source: Text
    content: Annotated[str, Field(max_length=32000, pattern=r"^[^\x00]*$")]


class Delivery(_Input):
    batch_id: BatchId
    project: Name
    tasks: list[Task] = Field(default_factory=list, max_length=5000)
    messages: list[Message] = Field(default_factory=list, max_length=10000)

    @model_validator(mode="after")
    def validate_content(self):
        if not self.tasks and not self.messages:
            raise ValueError("empty delivery")
        if self.project.strip() != self.project or not self.project.strip():
            raise ValueError("invalid project")
        if any(not t.title.strip() for t in self.tasks):
            raise ValueError("missing title")
        if any(
            not m.content.strip() or not m.source.strip() or not m.time.strip() for m in self.messages
        ):
            raise ValueError("incomplete message")
        return self


class Receipt(BaseModel):
    receipt_id: ReceiptId
    task_count: int
    message_count: int
    duplicate: bool
    sample: bool


class NewSource(_Input):
    name: Name
    scope: Scope


class SourceRequest(_Input):
    source_id: SourceId


class SwitchSource(SourceRequest):
    enabled: bool
    version: int = Field(ge=1)


class InboxPage(_Input):
    before: int | None = Field(default=None, ge=1, le=2**63 - 1)
    query: str = Field(default="", max_length=80)
    status: Literal["all", "pending", "used"] = "all"
    count_only: bool = False


class OpenDelivery(_Input):
    receipt_id: ReceiptId
    workspace_id: str | None = Field(default=None, pattern=r"^ws_[0-9a-f]{8,32}$")
    revision: int | None = Field(default=None, ge=1)


class Source(BaseModel):
    source_id: SourceId
    name: str
    scope: Scope
    enabled: bool
    version: int
    received: int
    last_received: str | None


class Batch(BaseModel):
    receipt_id: ReceiptId
    source_id: SourceId
    name: str
    batch_id: str
    project: str
    task_count: int
    message_count: int
    received_at: str
    workspace_id: str | None
    sample: bool


class Inbox(BaseModel):
    sources: list[Source]
    batches: list[Batch]
    before: int | None
    pending: int
    endpoint: str
