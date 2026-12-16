from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_phase1_demo_flow_with_real_uploaded_chunks(live_ollama) -> None:
    client = TestClient(create_app())

    kb_response = client.post(
        "/api/knowledge-bases",
        json={"name": "Demo KB", "description": "Phase 1 demo knowledge base"},
    )
    assert kb_response.status_code == 200
    kb_id = kb_response.json()["knowledge_base_id"]

    sample_text = (
        "闻达旧版的核心能力包括私有知识库、多模型适配、Auto 脚本、对话历史和内网部署。\n"
        "旧架构过时原因包括 Bottle 与 FastAPI 混合、浏览器 eval Auto 脚本、缺少记录账本、"
        "缺少引用和 grounding 验证。"
    )
    upload_response = client.post(
        "/api/documents/upload",
        data={"knowledge_base_id": kb_id, "text": sample_text},
    )
    assert upload_response.status_code == 200
    document = upload_response.json()

    chunks_response = client.get("/api/documents/%s/chunks" % document["document_id"])
    assert chunks_response.status_code == 200
    chunks = chunks_response.json()
    assert chunks
    assert sample_text[:20] in chunks[0]["text"]

    entities = client.get("/api/world/entities").json()
    external_ids = {entity["external_id"] for entity in entities}
    assert kb_id in external_ids
    assert document["document_id"] in external_ids
    assert chunks[0]["chunk_id"] in external_ids

    goal_response = client.post(
        "/api/goals",
        json={
            "goal": "请根据已上传项目文档，分析这个项目的核心能力和过时原因。",
            "knowledge_base_ids": [kb_id],
            "max_iterations": 3,
        },
    )
    assert goal_response.status_code == 200
    goal = goal_response.json()

    run_response = client.post(
        "/api/goals/%s/runs" % goal["goal_id"],
        json={"max_iterations": 3},
    )
    assert run_response.status_code == 200
    run = run_response.json()
    assert run["status"] == "completed"
    assert "Citations:" in run["final_answer"]

    records_response = client.get("/api/runs/%s/records" % run["run_id"])
    assert records_response.status_code == 200
    records = records_response.json()
    record_types = {record["record_type"] for record in records}
    assert {"goal", "retrieval", "model_invocation", "evidence", "verification", "decision"} <= record_types
    assert all(record["immutable"] is True for record in records)
    assert any(record["source_refs"] for record in records if record["record_type"] == "evidence")
    assert any(record["record_type"] == "tool_invocation" for record in records)
    verification = next(record for record in records if record["record_type"] == "verification")
    assert verification["content"]["eval_case_id"] == "eval_default_grounding"

    trace_response = client.get("/api/runs/%s/trace" % run["run_id"])
    assert trace_response.status_code == 200
    trace = trace_response.json()
    assert trace["raw_retrieved_chunks"]
    assert trace["citations"]
    assert trace["grounding_result"]["passed"] is True
    assert trace["grounding_result"]["score"] >= 0.6
    assert trace["context_packet_id"]
    assert trace["world_snapshot_id"]
    assert trace["eval_case_id"] == "eval_default_grounding"

    context_response = client.get("/api/context/runs/%s" % run["run_id"])
    assert context_response.status_code == 200
    context_packet = context_response.json()
    assert context_packet["context_packet_id"] == trace["context_packet_id"]
    assert any(source["source_type"] == "document_chunk" for source in context_packet["sources"])
    assert any(source["source_type"] == "tool_output" for source in context_packet["sources"])

    snapshot_response = client.get("/api/world/runs/%s/snapshot" % run["run_id"])
    assert snapshot_response.status_code == 200
    assert snapshot_response.json()["snapshot_id"] == trace["world_snapshot_id"]

    relations = client.get("/api/world/relations").json()
    relation_types = {relation["relation_type"] for relation in relations}
    assert "has_run" in relation_types
    assert "produces_record" in relation_types
    assert "references_evidence" in relation_types

    rag_debug_response = client.get("/api/rag-debug/runs/%s" % run["run_id"])
    assert rag_debug_response.status_code == 200
    assert rag_debug_response.json()["trace_id"] == trace["trace_id"]


def test_phase1_demo_flow_failure_records_when_evidence_missing(live_ollama) -> None:
    client = TestClient(create_app())
    kb_response = client.post(
        "/api/knowledge-bases",
        json={"name": "Empty KB", "description": "No documents"},
    )
    kb_id = kb_response.json()["knowledge_base_id"]

    goal_response = client.post(
        "/api/goals",
        json={
            "goal": "请根据项目文档分析证据不足场景。",
            "knowledge_base_ids": [kb_id],
            "max_iterations": 3,
        },
    )
    goal = goal_response.json()
    run_response = client.post(
        "/api/goals/%s/runs" % goal["goal_id"],
        json={"max_iterations": 3},
    )
    run = run_response.json()

    assert run["status"] == "failed"
    assert "证据不足" in run["final_answer"]
    assert run["iteration"] == 2
    assert client.get("/api/context/runs/%s" % run["run_id"]).status_code == 200
    assert client.get("/api/world/runs/%s/snapshot" % run["run_id"]).status_code == 200

    records = client.get("/api/runs/%s/records" % run["run_id"]).json()
    record_types = [record["record_type"] for record in records]
    assert "failure" in record_types
    assert record_types.count("verification") == 2
    assert any(
        record["record_type"] == "decision" and record["content"]["decision"] == "retry"
        for record in records
    )


def test_public_tool_invoke_rejects_restricted_dangerous_and_unknown() -> None:
    client = TestClient(create_app())

    listed_tools = client.get("/api/tools").json()
    listed_names = {tool["name"] for tool in listed_tools}
    assert "write_record" not in listed_names
    assert "legacy_auto_script" not in listed_names
    search_tool = next(tool for tool in listed_tools if tool["name"] == "search_knowledge")
    assert search_tool["tool_id"].startswith("tool_")
    assert search_tool["capability"] == "knowledge.search"
    assert search_tool["audit_required"] is True

    restricted = client.post(
        "/api/tools/invoke",
        json={
            "tool_name": "write_record",
            "run_id": "run_tool_test",
            "input": {"goal_id": "goal_tool_test", "content": {}},
        },
    ).json()
    dangerous = client.post(
        "/api/tools/invoke",
        json={
            "tool_name": "legacy_auto_script",
            "run_id": "run_tool_test",
            "input": {"goal_id": "goal_tool_test"},
        },
    ).json()
    unknown = client.post(
        "/api/tools/invoke",
        json={
            "tool_name": "not_a_tool",
            "run_id": "run_tool_test",
            "input": {"goal_id": "goal_tool_test"},
        },
    ).json()

    assert restricted["status"] == "failed"
    assert "not public safe" in restricted["error"]
    assert dangerous["status"] == "failed"
    assert "dangerous tool is blocked" in dangerous["error"]
    assert unknown["status"] == "failed"
    assert "unknown tool" in unknown["error"]
