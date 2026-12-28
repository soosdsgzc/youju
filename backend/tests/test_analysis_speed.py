
import secrets
"""只在本地模拟网关，覆盖请求选项、实际分析流程和计量。"""

import json
from dataclasses import replace

import httpx
import pytest

from app.core.config import Settings, load_settings
from app.main import create_app
from app.services.analysis import load_prompt
from app.services.model_client import APIexModelClient
from tests.authorized import owner_client
from tests.conftest import CHAT_OK, TASK_TABLE, decision_obj, model_response, upload

_SIMULATED_CREDENTIAL = secrets.token_urlsafe(24)


@pytest.fixture
def gateway(monkeypatch):
    requests = []
    responses = []

    def reply(self, request):
        requests.append(json.loads(request.content))
        text, details = responses.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": text, "reasoning_content": "private-test-trace"}}],
                "usage": {"prompt_tokens": 99, "completion_tokens": 50, "completion_tokens_details": details},
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    return requests, responses


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, "low"),
        ({"base_url": "https://aihubmix.com/v1/chat/completions/"}, "low"),
        ({"glm_reasoning_effort": " HIGH "}, "high"),
        ({"glm_reasoning_effort": "max"}, "max"),
        ({"glm_reasoning_effort": "none"}, "low"),
        ({"glm_reasoning_effort": "default"}, None),
        ({"prompt_version": "v3"}, "low"),
        ({"model": "other-model"}, None),
        ({"base_url": "https://other.invalid/v1"}, None),
    ],
)
def test_only_verified_model_uses_effort(gateway, changes, expected):
    requests, responses = gateway
    responses.append(('{"items":[]}', None))
    settings = replace(Settings(api_key=_SIMULATED_CREDENTIAL), **changes)
    messages = [{"role": "user", "content": "仅核对本批"}]
    result = APIexModelClient(settings).complete(messages)
    expected_payload = {"model": settings.model, "messages": messages, "temperature": 0.2}
    if expected:
        expected_payload["reasoning_effort"] = expected
    if expected == "low" and settings.prompt_version == "v4":
        expected_payload["response_format"] = {"type": "json_object"}
    assert requests == [expected_payload]
    assert result.usage == {"input_tokens": 99, "output_tokens": 50}


def test_glm_level_is_read_from_server_environment(monkeypatch):
    monkeypatch.setenv("APIEX_BASE_URL", "https://aihubmix.com/v1")
    monkeypatch.setenv("APIEX_MODEL", "glm-5.3-flash")
    monkeypatch.setenv("GLM_REASONING_EFFORT", "high")
    assert load_settings().reasoning_effort == "high"


def test_compact_output_retains_v4_rules_and_leaves_other_clients_unchanged():
    settings = Settings()
    full = (settings.prompt_dir / "review_v4.txt").read_text(encoding="utf-8")
    compact = load_prompt(settings)
    assert compact.startswith(full)
    assert "先逐条核对 open_actions" in compact[len(full) :]
    assert "证明完成的本批新依据" in compact[len(full) :]
    assert load_prompt(replace(settings, glm_reasoning_effort="default")) == full
    assert load_prompt(replace(settings, model="other-model")) == full


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        ({"reasoning_tokens": 0}, 12),
        ({"reasoning_tokens": 25}, 37),
        ({"reasoning_tokens": 51}, None),
        ({"reasoning_tokens": True}, None),
        (None, None),
    ],
)
def test_retry_preserves_checks_without_double_counting_or_saving_traces(
    tmp_path, gateway, details, expected
):
    requests, responses = gateway
    good = model_response(decisions=[decision_obj(proposed="周宁")])
    responses.extend([("{}", details), (json.dumps(good), {"reasoning_tokens": 12})])
    settings = Settings(data_dir=tmp_path, api_key=_SIMULATED_CREDENTIAL)
    with owner_client(create_app(settings=settings)) as client:
        ws = upload(client, task_table=TASK_TABLE, chat=CHAT_OK).json()
        payload = {"workspace_id": ws["workspace_id"], "revision": ws["revision"]}
        response = client.post("/api/analyze", json=payload)
        assert response.status_code == 200
        result = response.json()
        meta = result["analysis"]
        assert meta["requested_reasoning_effort"] == "low"
        assert meta["retries"] == 1
        assert meta["output_tokens"] == 100
        assert meta["reasoning_tokens"] == expected
        assert result["preview"]["decisions"][0]["state"] == "pending"
        cached = client.post("/api/analyze", json={**payload, "revision": result["revision"]})
        assert cached.json()["skip_reason"] == "cached_analysis"
        assert [r["reasoning_effort"] for r in requests] == ["low", "low"]
        assert "private-test-trace" not in json.dumps(requests) + response.text
        assert all(b"private-test-trace" not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


def test_compact_input_preserves_full_task_data_and_message_whitespace(tmp_path, gateway):
    requests, responses = gateway
    contents = []
    for level in ("low", "default"):
        responses.append((json.dumps(model_response(decisions=[decision_obj(proposed="周宁")])), None))
        settings = Settings(data_dir=tmp_path / level, api_key=_SIMULATED_CREDENTIAL, glm_reasoning_effort=level)
        with owner_client(create_app(settings=settings)) as client:
            chat = CHAT_OK.replace("希望本周上线", "希望本周  上线")
            ws = upload(client, task_table=TASK_TABLE, chat=chat).json()
            res = client.post("/api/analyze", json={k: ws[k] for k in ("workspace_id", "revision")})
            assert res.status_code == 200
            contents.append(requests[-1]["messages"][1]["content"])
    compact, regular = contents
    assert len(compact) < len(regular)
    assert json.loads(compact) == json.loads(regular)
    assert "本周  上线" in compact
    assert len(json.loads(compact)["tasks"]) == 4
    assert len(json.loads(compact)["new_records"]) == 2


def test_reuse_lasts_only_for_app_lifetime_without_cookies_or_prewarming(tmp_path, monkeypatch):
    calls = []

    def reply(transport, request):
        calls.append((transport, request.headers.get("cookie"), json.loads(request.content)["messages"]))
        return httpx.Response(
            200, headers={"set-cookie": "sample=ignore; Path=/"},
            json={"choices": [{"message": {"content": "{}"}}]},
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    settings = Settings(data_dir=tmp_path, api_key=_SIMULATED_CREDENTIAL)
    app = create_app(settings=settings)
    model = app.state.model_client
    with owner_client(app) as client:
        assert client.get("/api/health").status_code == 200
        assert not calls
        pooled = model._http
        assert pooled is not None and not pooled.is_closed
        first = [{"role": "user", "content": "first"}]
        second = [{"role": "user", "content": "second"}]
        model.complete(first)
        model.complete(second)
        assert len(calls) == 2 and calls[0][0] is calls[1][0]
        assert [c[1] for c in calls] == [None, None]
        assert [c[2] for c in calls] == [first, second]
        assert not pooled.cookies
    assert model._http is None and pooled.is_closed


def test_pool_failure_keeps_app_available_and_falls_back_to_single_request(tmp_path, monkeypatch, gateway):
    calls, responses = gateway
    original = httpx.Client

    def fail_pool_only(**kwargs):
        if "limits" in kwargs:
            raise RuntimeError("no pool")
        return original(**kwargs)

    monkeypatch.setattr(httpx, "Client", fail_pool_only)
    app = create_app(settings=Settings(data_dir=tmp_path, api_key=_SIMULATED_CREDENTIAL))
    responses.append(("{}", None))
    with owner_client(app) as client:
        assert client.get("/api/health").status_code == 200
        assert app.state.model_client._http is None
        app.state.model_client.complete([{"role": "user", "content": "single"}])
    assert len(calls) == 1
