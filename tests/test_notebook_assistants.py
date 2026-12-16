import json

import pytest
from fastapi.testclient import TestClient

from backend.app.api.notebooks import store
from backend.app.knowledge.assistants import DIFF, LOOKUP, READ, REVIEW
from backend.app.knowledge.workspace import Notebook
from backend.app.main import create_app
from backend.app.storage.persistent_store import SQLiteStateStore


@pytest.fixture
def project(tmp_path, live_ollama):
    path = str(tmp_path / "notebooks.sqlite")

    def reopen():
        app = create_app()
        app.dependency_overrides[store] = lambda: Notebook(SQLiteStateStore(path))
        return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5020))

    with reopen() as client:
        book = "/api/notebooks/" + client.post("/api/notebooks", json={"title": "版本对照"}).json()["id"]
        docs = [client.post(book + "/documents", files={"file": ("a.md", text.encode())},
                            data={"version": v}).json()["id"]
                for v, text in [("第一版", "签收期限为三天。"), ("修订版", "签收期限为五天。")]]
        yield client, book, docs, live_ollama, reopen


def config(model, **updates):
    return dict(dict(name="我的助手", role="逐项列出证据", provider="ollama", model=model,
                     skills=[REVIEW], allowed_tools=[READ, DIFF]), **updates)


def ask(docs, profile, **changes):
    return dict(dict(question="对照两版签收期限，逐条引用各自第一行的原文与编号。", documents=docs,
                     compare=True, assistant_revision=profile["id"], skill_key=REVIEW,
                     model=profile["model"], provider="ollama"), **changes)


def saved_turn(c, b, body):
    events = [json.loads(row) for row in c.post(b + "/ask", json=body).raise_for_status().text.splitlines()]
    assert events[-1]["type"] == "saved", events[-1]
    t = c.get(b).json()["turns"][-1]
    assert events[-1]["data"] == t["id"] and t["model"] == body["model"]
    assert t["answer"] == "".join(e["data"] for e in events[:-1])
    return t


def test_real_handler_receipts_and_restart(project):
    c, b, docs, model, reopen = project
    a = c.put(b + "/assistant", json=config(model)).raise_for_status().json()
    t = saved_turn(c, b, ask(docs, a))
    assert {item["ref"] for item in t["citations"]} == {"D1:L1", "D2:L1"}
    trace_url = b + "/assistant-executions/" + t["execution_id"]
    r = c.get(trace_url).json()
    assert r["execution"]["profile"]["role"] == "逐项列出证据"
    assert [i["tool_name"] for i in r["calls"]] == [READ, READ, DIFF]
    assert [i["input"]["document_id"] for i in r["calls"][:2]] == docs
    assert r["calls"][-1]["output"] == {"old_changed_lines": 1, "new_changed_lines": 1}
    note = c.post(b + "/turns/" + t["id"] + "/note").json()
    with reopen() as new:
        assert new.get(b).json()["assistant"] == a
        assert note in new.get(b).json()["notes"] and note["execution_id"] == t["execution_id"]
        updated = new.put(b + "/assistant", json=config(model, previous_revision=a["id"],
                          role="只给结论", skills=[LOOKUP], allowed_tools=[READ])).raise_for_status().json()
        assert new.post(b + "/ask", json=ask(docs, a)).status_code == 409
        other = saved_turn(new, b, ask(docs, updated, skill_key=LOOKUP))
        assert new.get(trace_url).json() == r and other["history_ids"] == [t["id"]]
        later = new.get(b + "/assistant-executions/" + other["execution_id"]).json()
        assert later["execution"]["profile"] == updated and later["result"]["status"] == "completed"
        assert [i["tool_name"] for i in later["calls"]] == [READ, READ]


def test_deny_before_read_and_no_plain_ask_bypass(project):
    c, b, docs, model, _ = project
    a = c.put(b + "/assistant", json=config(model, allowed_tools=[READ])).raise_for_status().json()
    assert c.post(b + "/ask", json=ask(docs, a)).status_code == 403
    assert c.post(b + "/ask", json=ask(docs, a, assistant_revision=None, skill_key=None)).status_code == 409
    assert c.post(b + "/ask", json=ask(docs, a, skill_key=LOOKUP)).status_code == 403
    assert c.post(b + "/ask", json=ask(docs, a, model="wenda-uninstalled:other")).status_code == 409
    detail = c.get(b).json()
    assert detail["turns"] == []
    denied, = detail["assistant_results"]
    assert denied["status"] == "blocked"
    attempt = c.get(b + "/assistant-executions/" + denied["id"]).json()["calls"]
    assert len(attempt) == 1 and attempt[0]["status"] == "failed" and not attempt[0]["output"]


def test_curated_catalog_and_scope(project):
    c, b, docs, model, _ = project
    assert {s["key"] for s in c.get("/api/notebooks/assistant-catalog").json()["skills"]} == {REVIEW, LOOKUP}
    for invalid in [config(model, skills=["Executable Skill"]), config(model, allowed_tools=["sandbox_cli"]),
                    config("cloud")]:
        assert c.put(b + "/assistant", json=invalid).status_code == 422
    a = c.put(b + "/assistant", json=config(model)).raise_for_status().json()
    foreign = "/api/notebooks/" + c.post("/api/notebooks", json={"title": "另一项目"}).json()["id"]
    private = c.post(foreign + "/documents", files={"file": ("secret.txt", b"not shared")},
                     data={"version": "V1"}).json()
    assert c.post(b + "/ask", json=ask([docs[0], private["id"]], a)).status_code == 404
    ex = c.get(b).json()["assistant_results"][-1]["execution_id"]
    assert c.get(foreign + "/assistant-executions/" + ex).status_code == 404
    assert c.get(b).json()["turns"] == []
