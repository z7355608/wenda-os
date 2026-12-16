"""MCP stdio tests. Use in-memory messages and an isolated FastAPI transport."""
from io import BytesIO
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import library
from backend.app.knowledge.workspace import Notebook
from backend.app.storage.persistent_store import SQLiteStateStore
from scripts import wenda_mcp as mcp

PROJECT = "d" * 32
INIT = dict(jsonrpc="2.0", method="initialize", id=0, params={"protocolVersion":"2025-11-25"})
READY = dict(jsonrpc="2.0", method="notifications/initialized")
LIST = dict(jsonrpc="2.0", method="tools/list", id=1)


def call(name="wenda_search", **args):
    return dict(jsonrpc="2.0", id=2, method="tools/call", params={"name":name, "arguments":args})


def exchange(reader, *messages):
    data = BytesIO(b"".join(json.dumps(msg).encode() + b"\n" for msg in messages))
    output = BytesIO()
    mcp.serve(mcp.Session(reader), data, output)
    return [json.loads(line) for line in output.getvalue().splitlines()]


def payload(msg):
    result = msg["result"]
    assert result["isError"] is False
    return json.loads(result["content"][0]["text"])["items"]


def test_mcp_stdio_search_scopes_real_local_library(monkeypatch, tmp_path):
    db = Notebook(SQLiteStateStore(str(tmp_path / "library.db")))
    db.append("book", {"title":"样例"}, PROJECT)
    db.document(PROJECT, "条款.md", "一版", "项目约定\n签收期限 37 天".encode())
    other = db.append("book", {"title":"其他"})["id"]
    db.document(other, "其他资料.md", "二版", "签收期限 896 天".encode())
    app = FastAPI()
    app.include_router(library.router)
    app.dependency_overrides[library.store] = lambda: db
    reader = mcp.Reader(PROJECT, 18080)
    with TestClient(app, base_url="http://127.0.0.1:18080", client=("127.0.0.1", 44444)) as client:
        def local(path, body):
            assert path == "/api/library/search"
            assert body == dict(project=PROJECT, q="签收期限", embedding="")
            return client.post(path, json=body).raise_for_status().json()

        monkeypatch.setattr(reader, "request", local)
        result = exchange(reader, INIT, READY, LIST, call(q="签收期限"))
    assert len(result) == 3
    assert result[0]["result"]["protocolVersion"] == "2025-11-25"
    assert [x["name"] for x in result[1]["result"]["tools"]] == ["wenda_search"]
    rows = payload(result[-1])
    assert len(rows) == 1 and rows[0]["line"] == 2 and rows[0]["quote"] == "签收期限 37 天"
    assert "896" not in rows[0]["quote"]


def test_mcp_history_opt_in_and_limit(monkeypatch):
    reader = mcp.Reader(PROJECT, 18080, True)
    ref = dict(name="文件", line=1, version="v1", sha256="b"*64, quote="项"*800)
    row = dict(book_id=PROJECT, run_id="run_example", status="completed", reason="supported", question="问题",
               answer="回答", citations=[ref]*4, secret="不可返回")

    def local(path):
        parsed = urlsplit(path)
        assert parsed.path == "/api/verifications/history"
        assert parse_qs(parsed.query) == dict(book_id=[PROJECT], page_size=["2"], status=["completed"],
                                             include_answer=["true"])
        return {"items":[dict(row, status="failed"), row]}

    monkeypatch.setattr(reader, "request", local)
    result = exchange(reader, INIT, READY, LIST, call("wenda_verifications", limit=2))
    assert len(result[1]["result"]["tools"]) == 2
    rows = payload(result[-1])
    assert len(rows) == 1 and "secret" not in rows[0]
    assert len(rows[0]["citations"]) == 2 and len(rows[0]["citations"][0]["quote"]) == 400


def test_mcp_scope_cannot_be_changed_by_protocol(monkeypatch):
    for project in ("", "   ", "../other", "one&other=2"):
        with pytest.raises(ValueError):
            mcp.Reader(project, 18080)
    reader = mcp.Reader(PROJECT, 18080)
    monkeypatch.setattr(reader, "request", lambda *args: pytest.fail("unexpected HTTP request"))
    messages = [call("wenda_verifications"), call(q="x", project="other"), call(q="x", embedding="a"),
                call(q="x", limit=6), call(q="x", limit=True), call(q=""), call("run_command", q="x")]
    notice = call(q="x")
    del notice["id"]
    result = exchange(reader, call(q="x"), INIT, READY, notice, *messages)
    assert len(result) == len(messages) + 2
    assert result[0]["error"]["code"] == -32002
    assert all(msg["error"]["code"] == -32602 for msg in result[2:])


def test_mcp_refuses_wrong_project_and_redirect(monkeypatch):
    reader = mcp.Reader(PROJECT, 18080)
    with monkeypatch.context() as patch:
        patch.setattr(reader, "request", lambda *a: {"items":[{"project":"another", "quote":"secret"}]})
        item = exchange(reader, INIT, READY, call(q="x"))[-1]
        assert item["result"]["isError"] and "secret" not in str(item)
    seen = []

    class Redirect:
        status = 302

        def __init__(self, host, port, timeout):
            seen.append((host, port))

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/api/library/search"

        def getresponse(self):
            return self

        def close(self):
            seen.append("closed")

    monkeypatch.setattr(mcp, "HTTPConnection", Redirect)
    item = exchange(reader, INIT, READY, call(q="x"))[-1]
    assert item["result"]["isError"] and seen == [("127.0.0.1", 18080), "closed"]
