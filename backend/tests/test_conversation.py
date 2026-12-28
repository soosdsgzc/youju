from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from tests.conftest import CHAT_OK, TASK_TABLE, decision_obj, model_response, upload


def url(w):
    return f"/api/conversations/{w['workspace_id']}/{w['batch_seq']}"


def version(w):
    return {k: w[k] for k in ("workspace_id", "revision")}


def ask(client, w, text, key="question-1", **extra):
    return client.post(
        "/api/conversations/question",
        json={
            **version(w),
            "question": text,
            "batch_seq": w["batch_seq"],
            "turn_id": key,
            **extra,
        },
    )


def practice(client):
    r = client.post("/api/conversations/example", json={})
    assert r.status_code == 200
    w = r.json()
    assert w["practice"] and w["counts"]["pending"] == 3 and w["analysis"]["calls"] == 0
    return w


def test_queue_is_independent_durable_and_cancellable(app_factory):
    c, model = app_factory([model_response(decisions=[decision_obj(proposed="周宁")])])
    w = upload(c, TASK_TABLE, CHAT_OK).json()
    started, release = Event(), Event()
    original = model.complete

    def slow(messages):
        started.set()
        assert release.wait(8)
        return original(messages)

    model.complete = slow
    with ThreadPoolExecutor() as pool:
        job = pool.submit(c.post, "/api/analyze", json={**version(w), "question": "谁接手了？"})
        try:
            assert started.wait(5)
            assert c.get(url(w)).json()["steps"][-1]["stage"] == "comparing"
            assert ask(c, w, "T-1 谁负责？").json()["turns"][0].get("answer") is None
            assert len(ask(c, w, "T-1 谁负责？").json()["turns"]) == 1
            assert len(ask(c, w, "会撤回", "question-2").json()["turns"]) == 2
            assert len(ask(c, w, "", "question-2", action="withdraw").json()["turns"]) == 1
        finally:
            release.set()
        response = job.result(timeout=6)
        assert response.status_code == 200
    other, _ = app_factory()
    data = other.get(url(w)).json()
    assert [step["stage"] for step in data["steps"]] == ["reading", "comparing", "validating", "ready"]
    assert "周宁" in str(data["opening"])
    assert len(data["turns"]) == 1
    turn = data["turns"][0]
    assert turn["answer"]["lines"][-1]["evidence_ids"] == ["M-1"]
    assert ask(c, w, "", action="withdraw").status_code == 409
    assert len(model.calls) == 1


def test_answer_and_receipts_frozen_across_undo_export_and_continue(app_factory):
    c, model = app_factory()
    w = practice(c)
    original = w
    saved = ask(c, w, "整理汇报").json()["turns"][0]["answer"]
    assert "待确认" in saved["draft"]
    assert c.get(f"/api/workspaces/{w['workspace_id']}").json()["revision"] == w["revision"]
    ids = [d["id"] for d in w["decisions"]]
    for key, action in [(ids[0], "confirm"), (ids[0], "undo"), *[(d, "confirm") for d in ids]]:
        r = c.post("/api/decisions", json={**version(w), "decision_id": key, "action": action})
        assert r.status_code == 200
        w = r.json()["preview"]
    assert "已撤销" in w["activity"][1]["text"]
    assert "已确认" in ask(c, w, "整理汇报", "question-2").json()["turns"][-1]["answer"]["draft"]
    assert c.get(url(w)).json()["turns"][0]["answer"] == saved
    assert ask(c, original, "过期", "question-3").status_code == 409
    w = c.post("/api/export", json=version(w)).json()["preview"]
    b = c.post("/api/continue", json=version(w)).json()
    assert b["batch_seq"] == 2 and not b["activity"]
    assert not b["practice"] and not b["warnings"]
    assert c.get(url(b)).json()["turns"] == []
    restored, _ = app_factory()
    data = restored.get(url(w)).json()
    assert data["archive"]["activity"][-1]["text"].startswith("已生成交接")
    assert data["archive"]["exported"]["available"]
    assert data["turns"][0]["answer"] == saved
    assert ask(c, w, "谁跟进").status_code == 409
    assert len(c.get("/api/conversations").json()["entries"]) == 2
    assert not model.calls


@pytest.mark.parametrize(
    ("q", "kind", "fragment"),
    [
        ("帮我回复客户", "reply", "具体时间"),
        ("18 日能上线吗？", "risk", "项目负责人"),
        ("谁要跟进？", "follow", "客服"),
        ("谁接手了？", "change", "周宁"),
        ("W-03 的依据是什么？", "source", "核查"),
        ("一键确认", "help", "没有改表"),
        ("宇宙多大？", "help", "没有找到"),
    ],
)
def test_answers_grounded_in_the_batch_only(app_factory, q, kind, fragment):
    c, model = app_factory()
    w = practice(c)
    reply = ask(c, w, q).json()["turns"][0]["answer"]
    assert reply["kind"] == kind and fragment in str(reply)
    refs = {i for row in reply["lines"] for i in row["evidence_ids"]}
    assert refs <= {m["编号"] for m in w["chats"]}
    if kind != "help":
        assert refs
    if kind == "reply":
        assert not any(word in reply["draft"] for word in ("销售", "项目负责人", "W-02", "18 日"))
    assert not model.calls


def test_isolated_batches_and_revision_gate(app_factory, tmp_path):
    c, model = app_factory()
    a, b = practice(c), practice(c)
    assert a["workspace_id"] != b["workspace_id"]
    assert ask(c, a, "   ").status_code == 400
    assert ask(c, a, "问" * 601).status_code == 400
    assert ask(c, a, "谁跟进", answer={"title": "不允许代答"}).status_code == 400
    assert ask(c, a, "谁跟进").status_code == 200
    assert ask(c, a, "另一个问题").status_code == 409
    assert c.get(url(b)).json()["turns"] == []
    assert c.get(url(a)[:-1] + "2").status_code == 404
    assert c.post("/api/continue", json=version(a)).status_code != 200
    assert "archive" not in c.get(url(a)).json()
    data = c.get("/api/conversations").json()
    assert "谁跟进" not in str(data) and "周宁" not in str(data)
    assert not model.calls
    log = tmp_path / "data" / "audit.jsonl"
    assert not log.exists() or "谁跟进" not in log.read_text()


def test_failed_attempt_and_retry_are_truthful(app_factory):
    c, model = app_factory(["not json", "not json"])
    w = upload(c, TASK_TABLE, CHAT_OK).json()
    assert ask(c, w, "谁来负责").status_code == 409
    assert c.post("/api/analyze", json=version(w)).status_code == 502
    stages = [s["stage"] for s in c.get(url(w)).json()["steps"]]
    assert stages[-1] == "failed" and "retrying" in stages and "ready" not in stages
    assert len(model.calls) == 2


def test_practice_uses_entered_question_without_running_analysis(app_factory):
    c, model = app_factory()
    q = "谁接手了账单导出，哪天交付？"
    w = c.post("/api/conversations/example", json={"question": q}).json()
    data = c.get(url(w)).json()
    assert data["question"] == q and data["steps"] == []
    assert data["opening_revision"] == w["revision"] and data["opening_at"]
    assert "周宁" in data["opening"]["title"] and "19" in data["opening"]["title"]
    assert "建议" in data["opening"]["title"]
    assert c.post("/api/conversations/example", json={"question": "？" * 601}).status_code == 400
    assert not model.calls


def test_unknown_identifier_never_answers_about_an_unrelated_task(app_factory):
    c, _ = app_factory()
    w = practice(c)
    a = ask(c, w, "W-99 谁负责，哪天交付？").json()["turns"][0]["answer"]
    assert a["kind"] == "help" and "W-99" in a["title"] and "周宁" not in str(a)
    a = ask(c, w, "看看 B-02 的原话", "question-2").json()["turns"][-1]["answer"]
    assert a["kind"] == "source" and a["lines"][0]["evidence_ids"] == ["B-02"]


def test_archive_keeps_counts_and_referenced_evidence_but_not_unrelated_chat(app_factory):
    c, _ = app_factory([model_response(decisions=[decision_obj(proposed="周宁")])])
    w = upload(c, TASK_TABLE, CHAT_OK).json()
    assert c.post("/api/analyze", json=version(w)).status_code == 200
    w = c.get(f"/api/workspaces/{w['workspace_id']}").json()
    w = c.post(
        "/api/decisions",
        json={
            **version(w),
            "decision_id": w["decisions"][0]["id"],
            "action": "confirm",
        },
    ).json()["preview"]
    exported = c.post("/api/export", json=version(w)).json()
    b = c.post("/api/continue", json=version(exported["preview"])).json()
    assert not b["warnings"]
    archive = c.get(url(w)).json()["archive"]
    assert archive["files"]["chat"]["record_count"] == len(w["chats"])
    # M-2 automatically became an open verification item. Both citations must survive.
    assert [m["编号"] for m in archive["chats"]] == ["M-1", "M-2"]
    assert archive["items"][0]["evidence_ids"] == ["M-2"]
    # Repeating the same batch produces no fresh citations.
    second = upload(c, chat=CHAT_OK, workspace_id=b["workspace_id"]).json()
    assert c.post("/api/analyze", json=version(second)).status_code == 200
    second = c.get(f"/api/workspaces/{b['workspace_id']}").json()
    exported = c.post("/api/export", json=version(second)).json()
    assert c.post("/api/continue", json=version(exported["preview"])).status_code == 200
    duplicate = c.get(url(second)).json()["archive"]
    assert duplicate["files"]["chat"]["record_count"] == 2
    assert duplicate["chats"] == []


def test_recover_opening_after_interrupted_publication(app_factory, tmp_path):
    import json

    c, _ = app_factory([model_response(decisions=[decision_obj(proposed="周宁")])])
    w = upload(c, TASK_TABLE, CHAT_OK).json()
    q = "谁接手了？"
    assert c.post("/api/analyze", json={**version(w), "question": q}).status_code == 200
    expected = c.get(url(w)).json()["opening"]
    # Simulate the journal generation immediately before the atomic workspace commit.
    file = tmp_path / "data" / "conversations" / w["workspace_id"] / "1.json"
    stale = json.loads(file.read_text())
    stale.pop("opening")
    stale["steps"].pop()
    file.write_text(json.dumps(stale))
    other, _ = app_factory()
    assert other.get(url(w)).json()["opening"] == expected
    assert ask(other, w, "整理汇报").json()["opening"] == expected


def test_scoped_questions_keep_one_task_over_turns_and_restart(app_factory):
    c, model = app_factory()
    w = practice(c)

    def turn(client, q, key):
        return ask(client, w, q, key).raise_for_status().json()["turns"][-1]["answer"]

    first = turn(c, "W-01 谁接手了？", "context-1")
    assert first["focus_id"] == "W-01" and not first["inherited"]
    why = turn(c, "为什么？", "context-2")
    assert why["focus_id"] == "W-01" and why["inherited"] and "W-02" not in str(why)
    assert len(why["lines"]) == 1 and why["lines"][0]["evidence_ids"] == ["B-01"]
    assert "请假" in why["lines"][0]["text"] and "B-05" not in str(why)
    another, _ = app_factory()
    after = turn(another, "那谁跟进？", "context-3")
    assert after["inherited"] and after["focus_id"] == "W-01"
    assert "客服" in str(after) and "销售" not in str(after)
    assert turn(another, "W-02 怎么回复客户？", "context-4")["focus_id"] == "W-02"
    assert "销售" in str(turn(another, "这条谁来跟进？", "context-5"))
    all_actions = turn(another, "整个项目谁要跟进？", "context-6")
    assert "销售" in str(all_actions) and "客服" in str(all_actions) and not all_actions["focus_id"]
    ambiguous = turn(another, "那这项呢？", "context-7")
    assert ambiguous["kind"] == "help" and "客服" not in str(ambiguous)
    assert not model.calls


def test_filter_by_decision_status_without_mixing_suggestions(app_factory):
    c, model = app_factory()
    w = practice(c)
    for item, operation in zip(w["decisions"], ("confirm", "reject"), strict=False):
        data = {**version(w), "decision_id": item["id"], "action": operation}
        if operation == "reject":
            data["reason"] = "还要核实"
        w = c.post("/api/decisions", json=data).raise_for_status().json()["preview"]
    for n, (query, state) in enumerate(
        [("只看待确认", "待确认"), ("哪些已被否决", "已否决"), ("已经确认的呢", "已确认")]
    ):
        a = ask(c, w, query, f"statuses-{n}").json()["turns"][-1]["answer"]
        assert len(a["lines"]) == 1 and state in a["lines"][0]["text"] and a["lines"][0]["evidence_ids"]
    assert "0 条" in ask(c, w, "暂缓的有哪些", "statuses-3").json()["turns"][-1]["answer"]["title"]
    assert not model.calls


def test_named_followup_and_implicit_focus_never_modify_the_table(app_factory):
    c, model = app_factory()
    w = practice(c)
    follow = ask(c, w, "客服需要跟进什么？").json()["turns"][-1]["answer"]
    assert "销售" not in str(follow) and "客服" in str(follow) and follow["focus_id"] == "W-01"
    owners = ask(c, w, "谁接手了？", "implicit-1").json()["turns"][-1]["answer"]
    assert owners["focus_id"] == "W-01"
    refs = ask(c, w, "依据呢？", "implicit-2").json()["turns"][-1]["answer"]
    assert refs["inherited"] and "W-03" not in str(refs) and "B-01" in str(refs)
    unknown = ask(c, w, "那 W-89 是谁负责？", "implicit-3").json()["turns"][-1]["answer"]
    assert not unknown["focus_id"] and not unknown["inherited"] and "周宁" not in str(unknown)
    assert (
        c.get("/api/workspaces/" + w["workspace_id"]).json()["revision"] == w["revision"]
        and not model.calls
    )


def test_reply_continuation_never_switches_to_an_unrelated_customer(app_factory):
    c, model = app_factory()
    w = practice(c)

    def turn(text, index):
        return ask(c, w, text, f"client-{index}").raise_for_status().json()["turns"][-1]["answer"]

    assert turn("这项谁来跟进？", 0)["kind"] == "help"
    assert turn("W-01 的依据呢？", 1)["focus_id"] == "W-01"
    blocked = turn("帮我回复客户", 2)
    assert blocked["kind"] == "help" and not blocked["draft"] and "W-02" not in str(blocked)
    assert turn("W-02 的依据呢？", 3)["focus_id"] == "W-02"
    draft = turn("帮我回复客户", 4)
    assert draft["focus_id"] == "W-02" and draft["inherited"] and draft["draft"]
    assert "18 日" not in draft["draft"] and "销售" not in draft["draft"]
    assert not model.calls
