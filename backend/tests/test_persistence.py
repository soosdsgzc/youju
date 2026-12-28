from __future__ import annotations

import secrets

import json

from app.core.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.services.model_client import APIexModelClient, ModelCallResult
from app.services.workspace_store import WorkspaceStore
from tests.authorized import owner_client
from tests.conftest import CHAT_OK, TASK_TABLE, FakeModelClient, model_response, upload

_SIMULATED_CREDENTIAL = secrets.token_urlsafe(24)


class SimpleModelClient:
    def complete(self, messages):
        return ModelCallResult(
            content=json.dumps(
                model_response(
                    decisions=[
                        {
                            "task_id": "T-1",
                            "summary": "交接",
                            "changes": [{"field": "责任人", "proposed": "周宁"}],
                            "evidence_ids": ["M-1"],
                            "reason": "负责人明确。",
                        }
                    ],
                    unchanged=[{"task_id": "T-2", "reason": "无变化", "evidence_ids": ["M-2"]}],
                ),
                ensure_ascii=False,
            ),
            usage={"input_tokens": 10, "output_tokens": 5},
            request_id="req_persist",
            duration_ms=1,
        )


def test_workspace_survives_restart(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", api_key="")
    app1 = create_app(settings=settings, model_client=FakeModelClient([model_response()]))
    client1 = owner_client(app1)
    ws = upload(client1, task_table=TASK_TABLE, chat=CHAT_OK).json()
    wsid = ws["workspace_id"]

    # 新进程（新 app 实例、新模型客户端）从同一 data 目录读回
    app2 = create_app(settings=settings, model_client=SimpleModelClient())
    client2 = owner_client(app2)
    loaded = client2.get(f"/api/workspaces/{wsid}")
    assert loaded.status_code == 200
    assert loaded.json()["files"]["task_table"]["task_count"] == 4
    assert len(loaded.json()["chats"]) == 2

    r = client2.post("/api/analyze", json={"workspace_id": wsid, "revision": ws["revision"]})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r = client2.post(
        "/api/decisions",
        json={"workspace_id": wsid, "revision": rev, "decision_id": "K1", "action": "confirm"},
    )
    assert r.status_code == 200

    app3 = create_app(settings=settings, model_client=SimpleModelClient())
    client3 = owner_client(app3)
    restored = client3.get(f"/api/workspaces/{wsid}").json()
    tasks = {t["编号"]: t for t in restored["tasks"]}
    assert tasks["T-1"]["责任人"] == "周宁"
    assert restored["counts"]["confirmed"] == 1

    # 审计文件仅记录操作信息，排除正文和认证信息。
    audit_file = settings.data_dir / "audit.jsonl"
    assert audit_file.exists()
    text = audit_file.read_text(encoding="utf-8")
    events = [json.loads(line) for line in text.splitlines() if line.strip()]
    assert {"import", "analyze", "decision"}.issubset({e["event"] for e in events})
    assert "改由周宁接手" not in text
    assert "APIEX_API_KEY" not in text


def test_corrupt_workspace_returns_unified_error(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", api_key="")
    app = create_app(settings=settings, model_client=FakeModelClient([]))
    client = owner_client(app)
    wsid = upload(client, task_table=TASK_TABLE).json()["workspace_id"]
    store = WorkspaceStore(settings.data_dir)
    path = store.path_for(wsid)

    path.write_text("{broken json", encoding="utf-8")
    r = client.get(f"/api/workspaces/{wsid}")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "WORKSPACE_CORRUPT"
    assert "Traceback" not in r.text

    path.write_text(json.dumps({"schema_version": 99, "workspace": {}}), encoding="utf-8")
    r = client.get(f"/api/workspaces/{wsid}")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "WORKSPACE_CORRUPT"

    r = client.get("/api/workspaces/../../../etc/passwd")
    assert r.status_code == 404


def test_model_client_without_key_returns_not_configured():
    settings = Settings(api_key="")
    client = APIexModelClient(settings)
    try:
        client.complete([{"role": "user", "content": "hi"}])
        raise AssertionError("应该抛出错误")
    except AppError as exc:
        assert exc.code == "MODEL_NOT_CONFIGURED"
        assert exc.status_code == 503


def test_model_client_connection_failure_is_normalized_and_recoverable():
    # 用不可连接的本地地址模拟模型失败（不触网、不花费）
    broken = Settings(api_key=_SIMULATED_CREDENTIAL, base_url="http://127.0.0.1:9", model_timeout_seconds=2)
    client = APIexModelClient(broken)
    try:
        client.complete([{"role": "user", "content": "ping"}])
        raise AssertionError("应该抛出连接失败")
    except AppError as exc:
        assert exc.code == "MODEL_ERROR"
        assert exc.status_code == 502
        assert _SIMULATED_CREDENTIAL not in exc.message

    # 换回可用配置后客户端可正常构造（真实调用由 smoke.py 验证）
    recovered = Settings(api_key=_SIMULATED_CREDENTIAL, base_url="https://aihubmix.com/v1")
    assert APIexModelClient(recovered).settings.base_url == "https://aihubmix.com/v1"
