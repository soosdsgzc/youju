from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.model_client import ModelCallResult
from tests.authorized import owner_client

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent


class FakeModelClient:
    """测试用模型替身：不访问网络，按顺序返回预设响应或抛错。"""

    def __init__(self, responses: list | None = None):
        self.responses = list(responses or [])
        self.calls: list[list[dict]] = []
        self.cost: float | None = None

    def complete(self, messages: list[dict]) -> ModelCallResult:
        self.calls.append(json.loads(json.dumps(messages, ensure_ascii=False)))
        if not self.responses:
            raise AssertionError("FakeModelClient 没有准备响应")
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        if isinstance(nxt, str):
            content = nxt
        else:
            content = json.dumps(nxt, ensure_ascii=False)
        return ModelCallResult(
            content=content,
            usage={"input_tokens": 100, "output_tokens": 50},
            request_id=f"req_test_{len(self.calls)}",
            duration_ms=12,
            cost=self.cost,
        )


@pytest.fixture
def app_factory(tmp_path):
    def factory(responses: list | None = None, **overrides):
        params = {
            "data_dir": tmp_path / "data",
            "api_key": "",
            "model_timeout_seconds": 5.0,
            "max_model_calls": 2,
        }
        params.update(overrides)
        settings = Settings(**params)
        model_client = FakeModelClient(responses or [])
        app = create_app(settings=settings, model_client=model_client)
        return owner_client(app), model_client

    return factory


def upload(client: TestClient, task_table=None, chat=None, workspace_id=None, task_name="任务表.csv", chat_name="聊天.csv"):
    files = {}
    if task_table is not None:
        raw = task_table.encode("utf-8-sig") if isinstance(task_table, str) else task_table
        files["task_table"] = (task_name, raw, "text/csv")
    if chat is not None:
        raw = chat.encode("utf-8-sig") if isinstance(chat, str) else chat
        files["chat"] = (chat_name, raw, "text/csv")
    data = {"workspace_id": workspace_id} if workspace_id else {}
    return client.post("/api/import", files=files, data=data)


def model_response(decisions=None, risks=None, items=None, unchanged=None, actions=None, action_updates=None):
    return {
        "decisions": decisions or [],
        "risks": risks or [],
        "items": items or [],
        "unchanged": unchanged or [],
        "actions": actions or [],
        "action_updates": action_updates or [],
    }


def decision_obj(task_id="T-1", field="责任人", proposed="新负责人", evidence=None, **extra):
    out = {
        "task_id": task_id,
        "summary": f"更新 {task_id} 的{field}",
        "changes": [{"field": field, "proposed": proposed}],
        "evidence_ids": evidence or ["M-1"],
        "reason": "项目负责人明确说了调整。",
        "uncertain_points": [],
    }
    out.update(extra)
    return out


TASK_TABLE = (
    "编号,工作项,责任人,当前安排,截止日,验收条件\n"
    "T-1,导出账单,林川,开发中,9 月 18 日,跨页导出无遗漏，总额可核对\n"
    "T-2,邀请审批,周宁,本期不做,未定,未定\n"
    "T-3,旧链接核查,周宁,等待核查,9 月 16 日,确认影响范围\n"
    "T-4,费用查看,林川,待需求确认,未定,明确统计口径\n"
)

CHAT_OK = (
    "编号,时间,来源,内容\n"
    "M-1,9 月 16 日 09:00,项目负责人,T-1 改由周宁接手，交付日调整到 9 月 19 日，验收条件不变。\n"
    "M-2,9 月 16 日 10:00,销售,T-2 希望本周上线。\n"
)
