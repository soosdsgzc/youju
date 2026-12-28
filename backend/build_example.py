"""Build solely from the two public examples. No login, environment, network or production data."""
import csv
import io
import json
import tempfile
from pathlib import Path

from app.schemas.api import DecisionRequest
from app.services.answers import answer
from app.services.decisions import apply_decision
from app.services.exports import run_export
from app.services.practice import open_practice
from app.services.workspace_store import WorkspaceStore

OUT = Path(__file__).resolve().parents[1] / "frontend" / "demo" / "example.json"


class ExampleStore(WorkspaceStore):
    def new_id(self):
        return "ws_000000000000"


def build():
    with tempfile.TemporaryDirectory() as directory:
        store = ExampleStore(directory)
        preview = open_practice(store, 1024 * 1024)
        w = store.load(preview["workspace_id"])
        assert len(preview["tasks"]) == 4 and len(preview["chats"]) == 6
        questions = {"reply": "W-02，帮我回复客户", "follow": "谁要跟进？",
                     "handoff": "W-01 谁接手了，哪天交付？", "risk": "W-02 有什么风险？"}
        replies = {key: answer(w, preview, q) for key, q in questions.items()}
        # A deferred decision preserves its source quote. The browser keeps only
        # the relevant quotes and creates the decision rows from the user's actions.
        for d in preview["decisions"]:
            req = DecisionRequest(workspace_id=w["workspace_id"], revision=w["revision"],
                                  decision_id=d["id"], action="defer", reason="等待核对")
            apply_decision(w, req)
        csv_data = run_export(w)["result"]["files"]["task_table"]["content"]
        sheet = json.loads(next(csv.DictReader(io.StringIO(csv_data.lstrip("\ufeff"))))["核对记录"])["sheet"]
        return {"sheet": sheet, "replies": replies}


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
