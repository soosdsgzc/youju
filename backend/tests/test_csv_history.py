from __future__ import annotations

import csv
import io
import json

from tests.conftest import CHAT_OK, TASK_TABLE, upload


def read_csv(path):
    return path.read_text(encoding="utf-8-sig")






def test_csv_validation_errors(app_factory):
    client, _ = app_factory()
    cases = [
        ("编号,工作项,责任人,当前安排,截止日,验收条件,核对记录\nT-1,a,b,c,d,e\n", "INVALID_CSV"),
        ("编号,编号,责任人,当前安排,截止日,验收条件\nT-1,a,b,c,d,e\n", "INVALID_CSV"),
        ("编号,工作项,责任人,当前安排,截止日\nT-1,a,b,c,d\n", "INVALID_CSV"),
        ("编号,工作项,责任人,当前安排,截止日,验收条件\n,a,b,c,d,e\n", "INVALID_CSV"),
        ("编号,工作项,责任人,当前安排,截止日,验收条件\nT-1,a,b,c,d,e\nT-1,x,y,z,1,2\n", "INVALID_CSV"),
        ("编号,工作项,责任人,当前安排,截止日,验收条件\n", "INVALID_CSV"),
    ]
    for text, code in cases:
        r = upload(client, task_table=text)
        assert r.status_code == 400, (text, r.text)
        assert r.json()["error"]["code"] == code
        assert "任务表.csv" in r.json()["error"]["message"] or "文件" in r.json()["error"]["message"]

    base = upload(client, task_table=TASK_TABLE).json()
    ws = base["workspace_id"]
    bad_chats = [
        "编号,时间,来源\nM-1,a,b\n",
        "编号,时间,来源,内容\nM-1,a,b,c\nM-1,a,b,不同内容\n",
        "编号,时间,来源,内容\n,a,b,c\n",
        "编号,时间,来源,内容\n",
    ]
    for text in bad_chats:
        r = upload(client, chat=text, workspace_id=ws)
        assert r.status_code == 400
        assert r.json()["error"]["code"] in ("INVALID_CSV", "CONFLICTING_CHAT_RECORD")


def test_chat_identical_duplicates_collapsed(app_factory):
    client, _ = app_factory()
    ws = upload(client, task_table=TASK_TABLE).json()["workspace_id"]
    chat = (
        "编号,时间,来源,内容\n"
        "M-1,9 月 16 日 09:00,项目负责人,T-1 改由周宁接手。\n"
        "M-1,9 月 16 日 09:00,项目负责人,T-1 改由周宁接手。\n"
    )
    r = upload(client, chat=chat, workspace_id=ws)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["files"]["chat"]["record_count"] == 1
    assert data["files"]["chat"]["raw_record_count"] == 2
    assert data["chat_duplicate_count"] == 1
    assert data["new_record_count"] == 1
