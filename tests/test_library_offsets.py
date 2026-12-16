"""Offline tests for source positions, bounded candidates and model routing."""
import asyncio
import threading

import httpx

from backend.app.api import library
from backend.app.knowledge import search as retrieval
from backend.app.model_gateway.private_chat import PrivateChat


def document(text, key="d1"):
    return dict(project_id="p", id=key, name="说明", version="v1", sha256="s", text=text)


def test_offsets_match_codepoints_and_repeated_windows():
    prefix = "😊e\u0301\n\n  \n"
    text = prefix + "甲" * 398 + "签收期限" + "🍵" * 420 + "\n\n末行"
    docs = [document(text), document("签收期限 18 天", "d2")]
    windows = list(retrieval.passages(docs))
    assert [row["line"] for row in windows] == [1, 4, 4, 4, 6, 1]
    sources = {doc["id"]: doc["text"] for doc in docs}
    for row in windows:
        source = sources[row["document_id"]]
        assert source[row["start_offset"]:row["end_offset"]] == row["quote"]
    assert windows[2]["start_offset"] == len(prefix) + 340
    assert windows[4]["end_offset"] == len(text)
    result = asyncio.run(retrieval.search(docs, "签收期限"))
    assert result["passages"] == 6
    hits = {item["document_id"]: item for item in result["items"]}
    assert hits["d1"]["start_offset"] == len(prefix) + 340
    assert hits["d2"]["start_offset"] == 0
    assert all("签收期限" in item["quote"] for item in hits.values())


def test_lexical_windows_do_not_crowd_out_other_hits():
    text = ("开关 " * 5000) + "\n" + "\n".join(["开关"] * 13)
    result = asyncio.run(retrieval.search([document(text)], "开关", limit=10))
    assert len({row["line"] for row in result["items"]}) == 10
    assert result["items"][0]["line"] == 1


def test_semantic_candidates_are_bounded_and_keep_offsets(monkeypatch):
    async def fake(query, texts, model):
        assert len(texts) == 128 and model == "local-embed"
        return [1.0 if t == "第 91 行" else 0.1 for t in texts], "digest"

    monkeypatch.setattr(retrieval, "similarities", fake)
    text = "\n".join(f"第 {i} 行" for i in range(1, 180))
    result = asyncio.run(retrieval.search([document(text)], "行", "local-embed", limit=2))
    first = result["items"][0]
    assert first["line"] == 91 and result["embedded"] == 128 and result["passages"] == 179
    assert text[first["start_offset"]:first["end_offset"]] == "第 91 行"


def test_library_search_offloads_storage_and_ranking(monkeypatch):
    main = threading.get_ident()
    original = retrieval.bm25
    visited = []

    class Store:
        def get(self, kind, project):
            assert (kind, project) == ("book", "p")
            visited.append(threading.get_ident())

        def rows(self, kind, project):
            assert (kind, project) == ("document", "p")
            visited.append(threading.get_ident())
            return [document("一个项目")]

    def probe(query, rows):
        visited.append(threading.get_ident())
        return original(query, rows)

    monkeypatch.setattr(retrieval, "bm25", probe)
    result = asyncio.run(library.find(library.Query(q="项目", project="p"), Store()))
    assert result["items"][0]["end_offset"] == 4
    assert len(visited) == 3 and main not in visited


def test_vector_and_chat_models_have_disjoint_catalogs(monkeypatch):
    vectors = ["All-MiniLM:latest", "snowflake-arctic:large", "nomic-embed-text", "BAAI/BGE-M3", "bge:v1"]
    names = ["chat:latest", "qwen-cloud", *vectors]

    def response(req):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models":[{"name":name, "digest":"abc"} for name in names]
                                   + [{"name":"remote-embed", "remote_model":"foreign"},
                                      {"name":"remote-chat", "remote_host":"foreign"}]})
        assert req.url.path == "/models"
        return httpx.Response(200, json={"data":[{"id":name} for name in names]})

    def client(self, provider):
        return httpx.AsyncClient(base_url="http://127.0.0.1", transport=httpx.MockTransport(response))

    monkeypatch.setattr(PrivateChat, "client", client)
    assert list(asyncio.run(retrieval.available())) == vectors
    for provider in ("ollama", "compatible"):
        assert asyncio.run(PrivateChat().models(provider)) == ["chat:latest"]
