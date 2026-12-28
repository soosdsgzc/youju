from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ModelChange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    field: str
    proposed: str
    evidence_ids: list[str] = Field(default_factory=list)


class ModelDecision(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    summary: str
    changes: list[ModelChange] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = ""
    uncertain_points: list[str] = Field(default_factory=list)
    related_decision_id: str | None = None
    acceptance_claim: bool = False


class ModelRisk(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    summary: str
    evidence_ids: list[str] = Field(default_factory=list)
    next_action: str = ""


class ModelItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kind: Literal["to_create", "to_verify"]
    summary: str
    evidence_ids: list[str] = Field(default_factory=list)
    owner: str | None = None
    due: str | None = None
    questions: list[str] = Field(default_factory=list)
    reason: str = ""


class ModelUnchanged(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    reason: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class ModelAction(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str | None = None
    summary: str
    owner: str | None = None
    due: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class ModelActionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action_id: str
    resolution: str
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decisions: list[ModelDecision] = Field(default_factory=list)
    risks: list[ModelRisk] = Field(default_factory=list)
    items: list[ModelItem] = Field(default_factory=list)
    unchanged: list[ModelUnchanged] = Field(default_factory=list)
    actions: list[ModelAction] = Field(default_factory=list)
    action_updates: list[ModelActionUpdate] = Field(default_factory=list)
