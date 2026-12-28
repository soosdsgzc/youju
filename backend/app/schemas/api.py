from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CorrectionDecision(BaseModel):
    model_config = ConfigDict(extra="ignore")

    record_id: str
    action: Literal["adopt", "defer"]
    reason: str | None = None


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    question: str = Field(default="", max_length=600)
    prompt_version: str | None = None
    confirm_company_data: bool = Field(default=False, strict=True)
    confirm_corrections: list[str] = Field(default_factory=list)
    correction_decisions: list[CorrectionDecision] = Field(default_factory=list)


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    decision_id: str
    action: Literal["confirm", "modify", "reject", "defer", "undo"]
    changes: dict[str, str] | None = None
    reason: str | None = None
    confirm_acceptance: bool = False
    summary: str | None = None


class SplitDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    groups: list[list[str]]
    reason: str | None = None
    summaries: list[str] | None = None


class UnlinkReminderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    reason: str | None = None


class RegroupChange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    field: str
    evidence_ids: list[str] | None = None


class RegroupGroup(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str | None = None
    changes: list[RegroupChange] = Field(default_factory=list)
    related_decision_id: str | None = None


class RegroupRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    decision_ids: list[str]
    groups: list[RegroupGroup]
    reason: str | None = None


class RelationshipRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    decision_id: str
    # 必须显式传入：null 表示解除，字符串表示建立/改挂
    related_decision_id: str | None
    reason: str | None = None


class UndoMergeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)


class ActionDismissRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)


class EffortRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    quality_passed: bool = False
    quality_note: str | None = None
    manual_minutes: dict[str, float] = Field(default_factory=dict)
    tool_minutes: dict[str, float] = Field(default_factory=dict)
    notes: str | None = None


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)


class ContinueRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)


class ItemCloseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workspace_id: str
    revision: int = Field(ge=1)
    resolution: str
    evidence_ids: list[str] | None = None


class PracticeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(default="", max_length=600)


class ConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    workspace_id: str
    batch_seq: int = Field(ge=1)
    revision: int = Field(ge=1)
    action: Literal["ask", "withdraw"] = "ask"
    turn_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,64}$")
    question: str = Field(default="", max_length=600)
