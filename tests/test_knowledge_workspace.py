import asyncio
import json
import os

import pytest
from fastapi import HTTPException

from backend.app.knowledge.workspace import Notebook, citations, prepare
from backend.app.model_gateway.private_chat import PrivateChat, PrivateModelError, endpoints
from backend.app.storage.persistent_store import SQLiteStateStore


def test_notebook_snapshots_and_legacy_history(tmp_path):
    path = str(tmp_path / "knowledge.sqlite")
    n = Notebook(SQLiteStateStore(path))
    book = n.append("book", {"title": "文档对照"})["id"]
    docs = [n.document(book, "policy.md", v, txt.encode()) for v, txt in
            [("原版", "签收期限三天"), ("修订版", "签收期限五天")]]
    _, sources = prepare("哪些变化", docs, [], True)
    refs = citations("三天 [D1:L1] 改为五天 [D2:L1]", sources, True)
    for answer in ["没有引用", "[D1:L1]", "[D1:L1][D2:L9]"]:
        with pytest.raises(ValueError):
            citations(answer, sources, True)
    raw = json.dumps([dict(role="AI", content="聊天里的旧判断")]).encode()
    imported = n.legacy(book, raw)
    assert n.legacy(book, raw) == imported
    reopened = Notebook(SQLiteStateStore(path))
    detail = reopened.detail(book)
    assert detail["turns"] == [imported]
    prompt, _ = prepare("继续", docs, detail["turns"], True)
    assert "聊天里的旧判断" in prompt[1]["content"]
    assert reopened.get("document", refs[0]["document_id"], book)["text"] == refs[0]["quote"]
    with pytest.raises(HTTPException):
        reopened.get("document", docs[0]["id"], "unrelated")


def test_nonprivate_endpoint_rejected(monkeypatch):
    monkeypatch.setenv("WENDA_LOCAL_OLLAMA_URL", "https://example.com")
    with pytest.raises(PrivateModelError):
        endpoints()


def test_model_unavailable_never_substituted(live_ollama):
    g = PrivateChat()
    missing = "wenda-uninstalled:knowledge-check"
    assert missing not in asyncio.run(g.models("ollama"))

    async def call():
        return [s async for s in g.stream("ollama", missing, [])]

    with pytest.raises(PrivateModelError, match="重新选择"):
        asyncio.run(call())


def test_invalid_legacy_import_is_atomic(tmp_path):
    n = Notebook(SQLiteStateStore(str(tmp_path / "state.sqlite")))
    book = n.append("book", {"title": "历史"})["id"]
    with pytest.raises(HTTPException):
        n.legacy(book, b'[{"role":"user","content":"hello"},{"role":"system","content":"no"}]')
    assert n.detail(book)["turns"] == []


def test_switch_preserves_previous_model_and_context_contract(tmp_path, live_ollama):
    """Repeat on the installed model unless a second local model was selected explicitly."""
    from fastapi.testclient import TestClient
    from backend.app.api.notebooks import store
    from backend.app.main import create_app

    path = str(tmp_path / "state.sqlite3")
    other = os.getenv("WENDA_NEXT_MODEL") or live_ollama
    other = other.removeprefix("ollama/")
    assert "cloud" not in other.lower()

    def client():
        app = create_app()
        app.dependency_overrides[store] = lambda: Notebook(SQLiteStateStore(path))
        return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234))

    with client() as c:
        book = c.post("/api/notebooks", json={"title": "本地模型对话"}).json()["id"]
        base = "/api/notebooks/" + book
        doc = c.post(base + "/documents", files={"file": ("a.md", "签收期限为五天。".encode())},
                     data={"version": "1"}).json()["id"]
        body = dict(question="签收期限是多少？请原样摘抄并附行引用。", model=live_ollama, provider="ollama", documents=[doc])
        assert '"saved"' in c.post(base + "/ask", json=body).text
        first, = c.get(base).json()["turns"]
        assert "五天" in first["answer"] and "[D1:L1]" in first["answer"]
        note_path = base + "/turns/" + first["id"] + "/note"
        note = c.post(note_path).json()
        assert c.post(note_path).json() == note and note["answer"] == first["answer"]
    with client() as c:
        rejected = c.post(base + "/ask", json=dict(body, model="wenda-uninstalled:knowledge-check"))
        assert json.loads(rejected.text.splitlines()[-1])["type"] == "error"
        assert c.get(base).json()["turns"] == [first]
        assert '"saved"' in c.post(base + "/ask", json=dict(body, question="请再引用一次签收期限。", model=other)).text
        detail = c.get(base).json()
        turns = detail["turns"]
        assert detail["notes"] == [note] and turns[0] == first
        assert [t["model"] for t in turns] == [live_ollama, other]
        assert turns[1]["history_ids"] == [first["id"]]
        assert turns[0]["citations"] == turns[1]["citations"]
