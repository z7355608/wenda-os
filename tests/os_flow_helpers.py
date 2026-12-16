import hashlib
import json
import os
from typing import Any, Dict

from fastapi.testclient import TestClient

from backend.app.main import create_app


def create_os_demo_run(
    sample_text: str = (
        "闻达旧版核心能力包括私有知识库、多模型适配、Auto 脚本、对话历史和内网部署。\n"
        "旧架构过时原因包括缺少记录账本、缺少引用、缺少 grounding 验证。"
    ),
    question: str = "根据资料，闻达支持什么能力？",
) -> Dict[str, Any]:
    client = TestClient(create_app())
    kb = client.post(
        "/api/knowledge-bases",
        json={"name": "OS Test KB", "description": "Wenda OS test knowledge base"},
    ).json()
    document = client.post(
        "/api/documents/upload",
        data={"knowledge_base_id": kb["knowledge_base_id"], "text": sample_text},
    ).json()
    chunks = client.get("/api/documents/%s/chunks" % document["document_id"]).json()
    goal = client.post(
        "/api/goals",
        json={
            "goal": question,
            "knowledge_base_ids": [kb["knowledge_base_id"]],
            "max_iterations": 3,
        },
    ).json()
    run = client.post(
        "/api/goals/%s/runs" % goal["goal_id"],
        json={"max_iterations": 3},
    ).json()
    assert run["status"] == "completed", run
    records = client.get(f"/api/runs/{run['run_id']}/records").json()
    result = verify_inference(records)
    graph = client.get(f"/api/evidence/runs/{run['run_id']}").json()
    claim = next(c for c in graph["claims"] if c["claim_type"] == "answer")
    evidence = next(e for e in graph["evidence"] if e["evidence_id"] in claim["supported_by"])
    assert claim["text"] in evidence["quote"]

    return {
        "client": client,
        "kb": kb,
        "document": document,
        "chunks": chunks,
        "goal": goal,
        "run": run,
        "inference": result,
        "claim": claim,
        "evidence": evidence,
        "search": next(r["content"] for r in records if r["record_type"] == "tool_invocation"),
    }


def verify_inference(records):
    """Replay the run input digest from the frozen packet and check the actual Ollama terminal frame."""
    calls = [r for r in records if r["record_type"] == "model_invocation"]
    assert calls
    query, = [r["content"]["raw_goal"] for r in records if r["record_type"] == "goal"]
    for record in calls:
        call = record["content"]
        packet, = [r["content"] for r in records if r["record_id"] in record["depends_on"]
                   and r["record_type"] == "context"]
        assert call["context_packet_id"] == packet["context_packet_id"]
        assert call["status"] == "completed" and call["provider"] == "ollama"
        assert call["model"] == call["inference"]["model"] == os.environ["WENDA_KNOWLEDGE_MODEL"].strip()
        assert call["inference"]["done"] and call["inference"]["done_reason"] == "stop"
        assert call["inference"]["eval_count"] == call["usage"]["completion_tokens"] > 0
        assert call["output_sha256"] == hashlib.sha256(call["output"].encode()).hexdigest()
        sent = [{"role": "system", "content": call["system_prompt"]},
                {"role": "user", "content": f"Goal: {query}\n\nContext:\n{packet['final_context']}"}]
        encoded = json.dumps(sent, ensure_ascii=False, separators=(",", ":")).encode()
        assert call["messages_sha256"] == hashlib.sha256(encoded).hexdigest()
    return calls[-1]["content"]
