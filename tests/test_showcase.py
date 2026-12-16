"""Offline integrity of the example replay and local full-text retrieval."""
import asyncio
import hashlib
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.app.api.notebooks import store
from backend.app.knowledge.parser import DocumentParser
from backend.app.knowledge.search import bm25, require_local, search
from backend.app.knowledge.workspace import Notebook
from backend.app.main import create_app
from backend.app.model_gateway.private_chat import PrivateModelError
from backend.app.storage.persistent_store import SQLiteStateStore

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "backend/app/static/console/assets"


def test_shared_receipts_match_every_public_source():
    examples = json.loads((ROOT / "samples/showcase/cases.json").read_text())
    replay = json.loads((ASSETS / "replay.json").read_text())
    assert replay["model"] and len(replay["digest"]) == 64
    assert len(examples) == len(replay["cases"]) == 4
    for task, saved in zip(examples, replay["cases"]):
        assert task == {key: saved[key] for key in task}
        assert saved["hashes"] == [hashlib.sha256("\n".join(d["lines"]).encode()).hexdigest()
                                   for d in saved["documents"]]
        assert bool(saved["answer"]) == (task["reason"] == "supported")
        assert saved["calls"] and all(c["done_reason"] == "stop" and c["eval_count"] for c in saved["calls"])
        assert saved["events"][-1]["phase"] in ("completed", "insufficient")
        for ref in task["refs"]:
            first, second = ref.split(":")
            line = task["documents"][int(first[1:])-1]["lines"][int(second[1:])-1]
            if task["reason"] == "supported":
                assert line in saved["answer"]
    wrong = json.loads((ASSETS / "wrong-answer.json").read_text())
    assert wrong["question"] == examples[-1]["question"] and wrong["hashes"] == replay["cases"][-1]["hashes"]
    assert "餐费" in wrong["answer"] and "交通" in wrong["question"]
    assert replay["cases"][-1]["reason"] == "insufficient_evidence"


def test_sample_import_is_explicit_scoped_and_repeatable(tmp_path):
    db = Notebook(SQLiteStateStore(str(tmp_path / "examples.sqlite")))
    app = create_app()
    app.dependency_overrides[store] = lambda: db
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234)) as c:
        for page in ("knowledge", "chat", "recheck", "lab", "system"):
            assert c.get("/console/" + page).status_code == 200
        assert c.get("/console/assets/replay.json").is_success and not db.rows("book")

        def example(days):
            return c.post("/api/library/example", json={"key": "change", "days": days})

        assert example(0).status_code == 422
        a = example(92).json()
        assert a == example(92).json()
        b = example(72).json()
        assert a["book"] != b["book"]
        assert len(db.rows("book")) == 2 and len(db.rows("document")) == 4
        assert not db.rows("turn") and not db.rows("correction") and not db.db.list_payloads("workbench_task")
        r = c.post("/api/library/search", json={"project": a["book"], "q": "92 天"})
        hits = r.json()["items"]
        assert hits[0]["line"] == 3 and "92 天" in hits[0]["quote"]
        assert all(h["project"] == a["book"] for h in hits)
        assert c.post("/api/library/search", json={"q": "   "}).status_code == 422
        assert c.post("/api/library/search", json={"q": "Xxyyz"}).json()["items"] == []
        assert c.post("/api/library/search", json={"q": "foo"}, headers={"origin": "https://example.com"}).status_code == 403


def test_bm25_chinese_and_overlapping_windows():
    scores = bm25("镜头保修", ["镜头新款", "保修部门", "镜头保修"])
    assert scores.index(max(scores)) == 2
    docs = [dict(project_id="p", id="x", name="t", version="v", sha256="s",
                 text="\n\n" + "测试" * 198 + "刚好跨界命中" + "其它" * 400 + "\n")]
    data = asyncio.run(search(docs, "刚好跨界命中"))
    assert data["passages"] > 2 and data["embedded"] == 0
    assert len(data["items"]) == 1 and data["items"][0]["line"] == 3
    assert "刚好跨界命中" in data["items"][0]["quote"]


def test_no_lan_embedding(monkeypatch):
    monkeypatch.setenv("WENDA_LOCAL_OLLAMA_URL", "http://192.168.1.1:11434")
    with pytest.raises(PrivateModelError):
        require_local()


def test_word_table_rows_keep_their_location():
    import docx
    file = docx.Document()
    file.add_paragraph("现场签到")
    table = file.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "负责人"
    table.cell(1, 0).text = "收样"
    table.cell(1, 1).text = "小夏"
    file.add_paragraph("结束")
    data = io.BytesIO()
    file.save(data)
    assert DocumentParser().parse_bytes("sample.docx", data.getvalue()).splitlines() == [
        "现场签到", "项目 | 负责人", "收样 | 小夏", "结束"]


@pytest.mark.parametrize("name,number,series", [
    ("challenge", 8, [("first", ["H07"]), ("retest", [])]),
    ("followup", 5, [("first", ["N03"]), ("retest", ["N03"]), ("second-retest", [])]),
])
def test_challenge_keeps_first_failure_separate_from_seen_case_rerun(name, number, series):
    directory = ROOT / "samples" / name
    rows = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    raw = (directory / "cases.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == rows["input_sha256"]
    cases = json.loads(raw)
    assert len(cases) == number and rows["model"] == "qwen3:8b"
    for phase, expected_failures in series:
        attempts = rows["runs"][phase]
        assert len(attempts) == len(cases)
        missed = []
        for case, result in zip(cases, attempts):
            assert case["id"] == result["id"]
            assert result["source_sha256"] == [
                hashlib.sha256("\n".join(d["lines"]).encode()).hexdigest() for d in case["documents"]]
            assert result["calls"] and all(
                call["done_reason"] == "stop" and min(call["prompt_eval_count"], call["eval_count"]) > 0
                for call in result["calls"])
            quotes = []
            for ref in result["refs"]:
                doc, line = ref.split(":")
                quotes.append(case["documents"][int(doc[1:])-1]["lines"][int(line[1:])-1])
            if result["reason"] == "supported":
                assert result["status"] == "completed" and sorted(result["answer"].splitlines()) == sorted(quotes)
            else:
                assert result["status"] == "insufficient" and not result["answer"]
            if case["reason"] != result["reason"] or sorted(case["refs"]) != sorted(result["refs"]):
                missed.append(case["id"])
        assert missed == expected_failures
