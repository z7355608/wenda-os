from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from tests.os_flow_helpers import create_os_demo_run


def _source_ref(flow: dict) -> dict:
    chunk = flow["chunks"][0]
    return {
        "document_id": flow["document"]["document_id"],
        "chunk_id": chunk["chunk_id"],
        "title": flow["document"]["title"],
    }


def test_mcp_jsonrpc_discovery_and_safe_tool_call(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    records = client.get("/api/runs/%s/records" % flow["run"]["run_id"]).json()
    record_id = records[0]["record_id"]

    resources = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={"jsonrpc": "2.0", "id": 1, "method": "resources/list", "params": {}},
    ).json()
    tools = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ).json()
    prompts = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={"jsonrpc": "2.0", "id": 3, "method": "prompts/list", "params": {}},
    ).json()
    invocation = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "read_record",
                "arguments": {
                    "run_id": flow["run"]["run_id"],
                    "goal_id": flow["goal"]["goal_id"],
                    "record_id": record_id,
                },
            },
        },
    ).json()

    assert any(item["uri"] == "wenda://world/entities" for item in resources["result"]["resources"])
    assert "read_record" in {item["name"] for item in tools["result"]["tools"]}
    assert "knowledge_goal_loop" in {item["name"] for item in prompts["result"]["prompts"]}
    assert invocation["result"]["isError"] is False
    assert invocation["result"]["structuredContent"]["output"]["record"]["record_id"] == record_id


def test_mcp_jsonrpc_blocks_restricted_and_dangerous_tools_with_audit_record(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    run_id = flow["run"]["run_id"]
    goal_id = flow["goal"]["goal_id"]

    restricted = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={
            "jsonrpc": "2.0",
            "id": "restricted",
            "method": "tools/call",
            "params": {
                "name": "write_record",
                "arguments": {"run_id": run_id, "goal_id": goal_id, "record_type": "decision", "content": {}},
            },
        },
    ).json()
    dangerous = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={
            "jsonrpc": "2.0",
            "id": "dangerous",
            "method": "tools/call",
            "params": {
                "name": "legacy_auto_script",
                "arguments": {"run_id": run_id, "goal_id": goal_id},
            },
        },
    ).json()
    records = client.get("/api/runs/%s/records" % run_id).json()

    assert restricted["result"]["isError"] is True
    assert "not public safe" in restricted["result"]["structuredContent"]["error"]
    assert dangerous["result"]["isError"] is True
    assert "dangerous tool is blocked" in dangerous["result"]["structuredContent"]["error"]
    assert sum(1 for record in records if record["record_type"] == "tool_invocation") >= 3


def test_a2a_agent_card_and_task_callback_create_record_and_world_entity() -> None:
    client = TestClient(create_app())

    card = client.get("/api/compatibility/a2a/agent-card").json()
    callback = client.post(
        "/api/compatibility/a2a/tasks/callback",
        json={
            "task_id": "task_external_001",
            "external_agent": "external_reviewer",
            "status": "completed",
            "goal": "External reviewer finished a compatibility task.",
            "message": "External task completed.",
            "artifacts": {"summary": "ok"},
        },
    ).json()
    records = client.get("/api/runs/%s/records" % callback["run_id"]).json()
    entities = client.get("/api/world/entities", params={"external_id": "external_reviewer"}).json()

    assert "external_run_import" in card["capabilities"]
    assert callback["status"] == "accepted"
    assert any(record["record_id"] == callback["record_id"] for record in records)
    assert any(entity["entity_type"] == "agent" for entity in entities)


def test_openai_agents_trace_import_creates_run_records_world_and_evidence_graph(live_flow) -> None:
    flow = live_flow
    client = flow["client"]

    result = client.post(
        "/api/compatibility/adapters/openai-agents/import-trace",
        json={
            "external_run_id": "oa_trace_001",
            "goal": flow["goal"]["raw_goal"],
            "status": "completed",
            "final_answer": flow["run"]["final_answer"],
            "events": [
                {
                    "event_type": "model",
                    "phase": "act",
                    "model": flow["inference"]["model"],
                    "status": "completed",
                    "input": {"messages_sha256": flow["inference"]["messages_sha256"]},
                    "output": {"summary": flow["inference"]["output"], "usage": flow["inference"]["usage"]},
                },
                {
                    "event_type": "tool",
                    "phase": "act",
                    "tool_name": "search_knowledge",
                    "status": "completed",
                    "input": flow["search"]["input"],
                    "output": flow["search"]["output"],
                },
                {
                    "event_type": "evidence",
                    "phase": "verify",
                    "claim": flow["claim"]["text"],
                    "source_refs": [_source_ref(flow)],
                    "evidence": {k: flow["evidence"][k] for k in ("quote", "confidence", "grounding_score")},
                },
            ],
        },
    ).json()
    run_id = result["run_id"]
    world_graph = client.get("/api/world/runs/%s/graph" % run_id).json()
    record_graph = client.get("/api/records/runs/%s/graph" % run_id).json()
    evidence_graph = client.get("/api/evidence/runs/%s" % run_id).json()
    trace = client.get("/api/runs/%s/trace" % run_id).json()

    assert result["status"] == "completed"
    assert result["tool_invocation_record_ids"]
    assert result["model_invocation_record_ids"]
    assert result["evidence_ids"]
    assert {"claim", "evidence", "tool_invocation", "model_provider"} <= {
        entity["entity_type"] for entity in world_graph["entities"]
    }
    assert {"has_run", "produces_record", "supported_by", "references_evidence"} & {
        relation["relation_type"] for relation in world_graph["relations"]
    }
    assert record_graph["records"]
    assert evidence_graph["summary"]["evidence_count"] >= 1
    assert trace["metadata"]["adapter_id"] == "openai-agents"
    assert trace["context_packet_id"]
    assert trace["world_snapshot_id"]


def test_langgraph_import_creates_record_graph_and_world_snapshot(live_flow) -> None:
    flow = live_flow
    client = flow["client"]

    result = client.post(
        "/api/compatibility/adapters/langgraph/import-run",
        json={
            "external_run_id": "langgraph_run_001",
            "goal": "Import LangGraph state snapshots.",
            "status": "completed",
            "events": [
                {"event_type": "state", "phase": "observe", "content": {"step": "observe", "state": {"messages": 1}}},
                {
                    "event_type": "evidence",
                    "phase": "verify",
                    "claim": flow["claim"]["text"],
                    "source_refs": [_source_ref(flow)],
                    "evidence": {k: flow["evidence"][k] for k in ("quote", "confidence", "grounding_score")},
                },
            ],
        },
    ).json()
    record_graph = client.get("/api/records/runs/%s/graph" % result["run_id"]).json()
    snapshot = client.get("/api/world/runs/%s/snapshot" % result["run_id"]).json()

    assert result["status"] == "completed"
    assert record_graph["records"]
    assert snapshot["snapshot_id"] == result["world_snapshot_id"]
    assert snapshot["record_ids"]


def test_external_tool_registration_is_governed_by_toolcard_permissions(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]

    rejected = client.post(
        "/api/tools/register-external",
        json={
            "name": "external_shell",
            "description": "Should be rejected as dangerous.",
            "capability": "external.shell",
            "permission_level": "dangerous",
        },
    )
    registered = client.post(
        "/api/tools/register-external",
        json={
            "name": "external_ticket_lookup",
            "description": "External read-only lookup registered as restricted by default.",
            "capability": "external.ticket.lookup",
        },
    ).json()
    public_tools = client.get("/api/tools").json()
    invocation = client.post(
        "/api/tools/invoke",
        json={
            "tool_name": "external_ticket_lookup",
            "run_id": flow["run"]["run_id"],
            "input": {"goal_id": flow["goal"]["goal_id"], "ticket_id": "T-1"},
        },
    ).json()

    assert rejected.status_code == 400
    assert registered["permission_level"] == "restricted"
    assert registered["requires_human_approval"] is True
    assert "external_ticket_lookup" not in {tool["name"] for tool in public_tools}
    assert invocation["status"] == "failed"
    assert "not public safe" in invocation["error"]


def test_adapter_health_reports_implemented_and_unknown_adapter_failure() -> None:
    client = TestClient(create_app())

    implemented = client.get("/api/compatibility/adapters/openai-agents/health").json()
    unknown = client.get("/api/compatibility/adapters/not-real/health").json()

    assert implemented["status"] == "implemented"
    assert implemented["can_execute"] is True
    assert unknown["status"] == "failed"


def test_failed_external_import_produces_failure_record_and_trace() -> None:
    client = TestClient(create_app())

    result = client.post(
        "/api/compatibility/adapters/generic/import-run",
        json={
            "external_run_id": "bad_external_run",
            "goal": "Import a broken run.",
            "status": "completed",
            "events": [],
        },
    ).json()
    records = client.get("/api/runs/%s/records" % result["run_id"]).json()
    run = client.get("/api/runs/%s" % result["run_id"]).json()
    trace = client.get("/api/runs/%s/trace" % result["run_id"]).json()

    assert result["status"] == "failed"
    assert run["status"] == "failed"
    assert any(record["record_type"] == "failure" for record in records)
    assert any(record["record_type"] == "decision" for record in records)
    assert trace["metadata"]["adapter_id"] == "generic-external-run"
    assert trace["context_packet_id"]


def test_legacy_paths_are_still_present() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (root / relative_path).exists()
