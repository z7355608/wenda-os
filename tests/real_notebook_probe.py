"""Exercise the local document assistant against an isolated, empty Wenda instance."""
import hashlib
import json
import re
from pathlib import Path

import httpx


def run_notebook_probe(client: httpx.Client, model: str = "qwen3:8b") -> dict:
    """Use the assistant's public HTTP endpoints with an installed Ollama model."""
    if not __debug__:
        raise RuntimeError("验收需要开启 Python 断言")
    if client.base_url.host not in {"127.0.0.1", "::1", "localhost"} or client.follow_redirects:
        raise ValueError("需要仅访问本机且不跟随重定向的验收客户端")

    def get(path):
        return client.get(path).raise_for_status().json()

    if get("/api/health")["mode"] != "local" or get("/api/notebooks"):
        raise RuntimeError("文档助手验收需要独立启动的空白 local 实例")
    before = get("/api/workbench/state")
    if any(before.values()):
        raise RuntimeError("验收实例的模型实验室不为空，请检查临时数据库和实验目录")

    source = Path(__file__).resolve().parents[1] / "docs" / "TASK_IMPROVEMENT_WORKBENCH.md"
    raw = source.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    lines = raw.decode().splitlines()
    line, = [n for n, s in enumerate(lines, 1) if "文件最大 1 MB，提取正文最大 18000 字符" in s]
    book = client.post("/api/notebooks", json={"title": "工作台材料限制查证"}).raise_for_status().json()["id"]
    base = f"/api/notebooks/{book}"
    doc = client.post(base + "/documents", data={"version": "原版"},
                      files={"file": (source.name, raw, "text/markdown")}).raise_for_status().json()
    assert doc["sha256"] == sha
    skill, tool = "source_check@1.0.0", "notebook.read_version"
    target = {"provider": "ollama", "model": model}
    profile = client.put(base + "/assistant", json={
        **target, "name": "查证助手", "role": "只回答所问的限制及其原文行号。",
        "skills": [skill], "allowed_tools": [tool],
    }).raise_for_status().json()
    question = "工作台导入材料的文件大小和提取正文分别有什么上限？请按原文写出数值和单位，并标注行号。"
    payload = dict(target, question=question, documents=[doc["id"]], assistant_revision=profile["id"], skill_key=skill)
    pieces, saved = [], []
    with client.stream("POST", base + "/ask", json=payload, timeout=240) as response:
        response.raise_for_status()
        for row in response.iter_lines():
            event = json.loads(row)
            if event["type"] == "error":
                raise RuntimeError(event["data"])
            assert event["type"] in {"delta", "saved"} and not saved
            (pieces if event["type"] == "delta" else saved).append(event["data"])

    turn, = get(base)["turns"]
    assert saved == [turn["id"]] and pieces and turn["answer"] == "".join(pieces)
    assert turn["model"] == model and turn["provider"] == "ollama" and turn["question"] == question
    text = re.sub(r"[\s*`]", "", turn["answer"])
    assert re.search(r"(?<![\d.])1MB", text, re.I) and re.search(r"(?<![\d.])18,?000个?字符", text), turn["answer"]
    ref = f"D1:L{line}"
    assert f"[{ref}]" in turn["answer"] and ref in {c["ref"] for c in turn["citations"]}
    snapshot = get(base + "/documents/" + doc["id"])
    assert snapshot["sha256"] == sha and snapshot["text"].splitlines() == lines
    for citation in turn["citations"]:
        n = citation["line"]
        assert citation["document_id"] == doc["id"] and citation["sha256"] == sha
        assert citation["ref"] == f"D1:L{n}" and n > 0 and citation["quote"] == lines[n - 1]

    execution = get(base + "/assistant-executions/" + turn["execution_id"])
    call, = execution["calls"]
    assert execution["result"]["status"] == "completed" and execution["execution"]["skill"]["key"] == skill
    assert call["tool_name"] == tool and call["status"] == "completed"
    assert call["input"]["document_id"] == doc["id"] and call["output"]["sha256"] == sha
    note = client.post(base + "/turns/" + turn["id"] + "/note").raise_for_status().json()
    assert get(base)["notes"] == [note] and note["turn_id"] == turn["id"]
    assert all(note[k] == turn[k] for k in ("execution_id", "answer", "citations", "provider", "model"))
    assert get("/api/workbench/state") == before
    return dict(target, book_id=book, document_id=doc["id"], file=source.name, sha256=sha, question=question,
                answer=turn["answer"], streamed_deltas=len(pieces), line=line, quote=lines[line - 1],
                turn_id=turn["id"], execution_id=turn["execution_id"], skill=skill, tool=tool,
                tool_invocation_id=call["tool_invocation_id"], note_id=note["id"], workbench_unchanged=True)
