"""Isolated console conversation tests. No live inference or network required."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import chat
from backend.app.knowledge.chat import Chats, Send, model_messages
from backend.app.model_gateway.private_chat import PrivateChat, PrivateModelError
from backend.app.storage.persistent_store import SQLiteStateStore


class FakeGateway:
    def __init__(self):
        self.requests = []
        self.fail = False

    async def models(self, provider):
        assert provider == "ollama"
        return ["first", "second"]

    async def stream(self, provider, model, messages, *, receipt):
        assert provider == "ollama"
        self.requests.append((model, messages))
        yield "本地"
        if self.fail:
            raise PrivateModelError("连接提前结束")
        yield "回答"
        receipt.update(done=True, done_reason="stop", model=model, eval_count=4)


@pytest.fixture
def console(tmp_path):
    app = FastAPI()
    app.include_router(chat.router)
    path = str(tmp_path / "chat.sqlite3")
    gateway = FakeGateway()
    app.dependency_overrides[chat.store] = lambda: Chats(SQLiteStateStore(path))
    app.dependency_overrides[PrivateChat] = lambda: gateway
    with TestClient(app, base_url="http://127.0.0.1:18080", client=("127.0.0.1", 44222)) as client:
        yield client, gateway, path


BASE = "/api/chat"
MESSAGE = dict(request_id="a" * 32, question="给一段文字", model="first")


def stream(client, **body):
    response = client.post(BASE + "/stream", json={**MESSAGE, **body})
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.iter_lines()]


def test_stream_reopen_switch_model_history_and_replay(console):
    client, gateway, path = console
    assert client.get(BASE + "/models").json()["models"] == ["first", "second"]
    events = stream(client, role="编辑", template="summarize")
    assert [e["type"] for e in events] == ["delta", "delta", "saved"]
    saved = events[-1]["data"]
    assert "编辑" in gateway.requests[0][1][0]["content"]
    assert saved["template"]["name"] == "总结"
    assert saved["messages"][1]["content"] == "本地回答"
    assert stream(client, role="编辑", template="summarize") == [events[-1]]
    assert len(gateway.requests) == 1
    thread = saved["project_id"]
    assert Chats(SQLiteStateStore(path)).load(thread) == [saved]
    second = dict(thread_id=thread, previous=saved["id"], model="second",
                  request_id="b" * 32, question="继续")
    events = stream(client, **second)
    assert gateway.requests[-1][1][1:3] == saved["messages"]
    assert saved["role"] not in gateway.requests[-1][1][0]["content"]
    assert events[-1]["data"]["model"] == "second"
    rows = client.get(BASE + "/threads/" + thread).json()
    assert [row["model"] for row in rows] == ["first", "second"]
    assert client.post(BASE + "/search", json={"query": "继续"}).json()[0]["count"] == 4
    assert not client.post(BASE + "/search", json={"query": "无关"}).json()
    assert client.post(BASE + "/stream", json={**second, "question":"stale"}).status_code == 409
    assert len(gateway.requests) == 2


def test_legacy_roundtrip_inert_import_and_continuation(console):
    client, gateway, _ = console
    items = [dict(role="user", content="介绍一下"), dict(role="AI", content="<img src=x>")]
    payload = json.dumps([items[0], {**items[1], "sources":["私有材料"], "code":"forbidden"}]).encode()
    url = BASE + "/import"
    thread = client.post(url, files={"file":("old.json", payload)}).json()["thread_id"]
    assert client.post(url, files={"file":("old.json", payload)}).json()["thread_id"] == thread
    assert len(client.get(BASE + "/threads").json()) == 1
    detail = BASE + "/threads/" + thread
    original = client.get(detail).json()[0]
    assert client.get(detail + "/export").json() == items
    assert not gateway.requests
    saved = stream(client, thread_id=thread, previous=original["id"])[-1]["data"]
    assert saved["model"] == "first"
    assert gateway.requests[-1][1][1:3] == original["messages"]
    assert "私有材料" not in str(gateway.requests)
    assert len(client.get(detail + "/export").json()) == 4
    for bad in (b"{}", b'[{"role":"system","content":"x"}]', b'[{"role":"AI","content":""}]', b"[1]", b"bad"):
        assert client.post(url, files={"file":("bad.json", bad)}).status_code == 422
    assert client.post(url, files={"file":("big.json", b"x"*2000001)}).status_code == 413
    assert len(client.get(BASE + "/threads").json()) == 1


def test_custom_prompt_only_not_executable(console):
    client, gateway, _ = console
    url = BASE + "/templates"
    spec = {"name":"校对", "prompt":"检查错别字"}
    assert client.post(url, json={**spec, "script":"ignored"}).status_code == 422
    item = client.post(url, json=spec).json()
    assert client.post(url, json=spec).json() == item
    assert len(client.get(url).json()) == 4
    assert not gateway.requests
    assert client.post(url, json={**spec, "prompt":"changed"}).status_code == 409
    assert client.post(BASE + "/stream", json={**MESSAGE, "template":"unknown"}).status_code == 404
    saved = stream(client, template=item["id"])[-1]["data"]
    assert saved["template"]["name"] == "校对"
    assert "检查错别字" in gateway.requests[-1][1][0]["content"]


def test_loopback_scope_and_no_incomplete_output(console, monkeypatch):
    client, gateway, _ = console
    assert client.get(BASE + "/threads", headers={"Origin":"http://localhost:8888"}).status_code == 403
    assert client.get(BASE + "/models", headers={"Host":"example.com"}).status_code == 403
    assert client.post(BASE + "/stream", json={**MESSAGE, "model":"cloud:7b"}).status_code == 422
    for host in ("https://example.com", "http://192.168.1.23:11434"):
        monkeypatch.setenv("WENDA_LOCAL_OLLAMA_URL", host)
        assert client.get(BASE + "/models").status_code == 503
        assert client.post(BASE + "/stream", json=MESSAGE).status_code == 503
    assert not gateway.requests
    monkeypatch.setenv("WENDA_LOCAL_OLLAMA_URL", "http://127.0.0.1:11434")
    gateway.fail = True
    assert stream(client)[-1]["type"] == "error"
    assert not client.get(BASE + "/threads").json()
    assert not chat.active
    gateway.fail = False
    assert stream(client)[-1]["type"] == "saved"


def test_context_limits_only_affect_history():
    question = "甲" * 5000
    body = Send(**{**MESSAGE, "question":question})
    rows = [{"messages":[dict(role="user", content="乙" * 5000)]} for _ in range(50)]
    messages = model_messages(rows, body, None)
    assert sum(len(m["content"]) for m in messages) <= 6500
    assert messages[-1]["content"] == question
