import hashlib
import hmac
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.app.schemas.compatibility import MCPServerRegistration, MCPToolDescriptor
from backend.app.storage.db import AppState
from fastapi.testclient import TestClient

from backend.app.main import create_app
from tests.os_flow_helpers import create_os_demo_run


def test_mcp_server_registration_persists_across_restart() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_path = "%s/state.sqlite3" % tmp_dir
        state = AppState(state_db_path=db_path)
        server = MCPServerRegistration(
            name="Local Docs MCP",
            transport="local",
            tools=[MCPToolDescriptor(name="remote_lookup", description="Remote lookup")],
        )
        state.add_mcp_server(server)

        restarted = AppState(state_db_path=db_path)
        loaded = restarted.get_mcp_server(server.server_id)

        assert loaded is not None
        assert loaded.server_id == server.server_id
        assert loaded.tools[0].name == "remote_lookup"


def test_mcp_server_lifecycle_jsonrpc_read_and_prompt_get() -> None:
    client = TestClient(create_app())
    server = client.post(
        "/api/compatibility/mcp/servers",
        json={
            "name": "Registered MCP",
            "transport": "local",
            "tools": [{"name": "remote_lookup", "description": "Remote lookup"}],
        },
    ).json()
    connected = client.post("/api/compatibility/mcp/servers/%s/connect" % server["server_id"]).json()
    capabilities = client.get("/api/compatibility/mcp/servers/%s/capabilities" % server["server_id"]).json()
    probe = client.post("/api/compatibility/mcp/servers/%s/probe" % server["server_id"]).json()
    resource = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={"jsonrpc": "2.0", "id": 10, "method": "resources/read", "params": {"uri": "wenda://world/entities"}},
    ).json()
    prompt = client.post(
        "/api/compatibility/mcp/jsonrpc",
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "prompts/get",
            "params": {"name": "knowledge_goal_loop", "arguments": {"goal": "audit Wenda OS"}},
        },
    ).json()
    disconnected = client.post("/api/compatibility/mcp/servers/%s/disconnect" % server["server_id"]).json()

    assert connected["status"] == "connected"
    assert capabilities["validate_only"] is True
    assert probe["network_executed"] is False
    assert resource["result"]["contents"][0]["text"]["entities"]
    assert prompt["result"]["messages"][0]["role"] == "user"
    assert disconnected["status"] == "registered"


def test_mcp_client_tool_calls_are_governed_and_audited(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    run_id = flow["run"]["run_id"]
    goal_id = flow["goal"]["goal_id"]
    server = client.post(
        "/api/compatibility/mcp/servers",
        json={
            "name": "Remote MCP",
            "transport": "local",
            "tools": [
                {"name": "remote_lookup", "description": "Remote lookup"},
                {"name": "remote_delete", "description": "Dangerous remote delete", "permission_level": "dangerous"},
            ],
        },
    ).json()
    safe = client.post(
        "/api/compatibility/mcp/client/tools/call",
        json={"tool_name": "read_document_chunk", "run_id": run_id, "goal_id": goal_id, "arguments": {"chunk_id": flow["chunks"][0]["chunk_id"]}},
    ).json()
    restricted = client.post(
        "/api/compatibility/mcp/client/tools/call",
        json={"server_id": server["server_id"], "tool_name": "remote_lookup", "run_id": run_id, "goal_id": goal_id, "arguments": {"query": "x"}},
    ).json()
    dangerous = client.post(
        "/api/compatibility/mcp/client/tools/call",
        json={"server_id": server["server_id"], "tool_name": "remote_delete", "run_id": run_id, "goal_id": goal_id, "arguments": {"path": "data"}},
    ).json()
    approvals = client.get("/api/approvals").json()
    audit = client.get("/api/tools/invocations/%s/audit" % safe["tool_invocation_id"]).json()

    assert safe["status"] == "completed"
    assert safe["audit_record_ids"]
    assert audit
    assert restricted["status"] == "waiting_for_human"
    assert restricted["approval_id"]
    assert any(item["approval_id"] == restricted["approval_id"] for item in approvals)
    assert dangerous["status"] == "failed"
    assert dangerous["is_error"] is True


def test_a2a_agent_card_import_task_lifecycle_and_verified_callback(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    secret = "local-shared-secret"
    imported = client.post(
        "/api/compatibility/a2a/agent-cards/import",
        json={
            "card": {
                "name": "external_reviewer",
                "description": "External reviewer agent",
                "version": "0.1.0",
                "capabilities": ["review"],
                "security": {"callback": "hmac_sha256"},
            },
            "source": "local-test",
            "verification_secret": secret,
        },
    ).json()
    task = client.post(
        "/api/compatibility/a2a/tasks",
        json={"task_id": "task_verified_001", "external_agent": "external_reviewer", "goal": "review", "status": "submitted"},
    ).json()
    event = client.post(
        "/api/compatibility/a2a/tasks/%s/events" % task["task_id"],
        json={"task_id": task["task_id"], "event_type": "status", "status": "running", "message": "started"},
    ).json()
    payload = "%s:%s:%s:%s" % (task["task_id"], "external_reviewer", "completed", "done")
    signature = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    callback = client.post(
        "/api/compatibility/a2a/tasks/callback",
        json={
            "task_id": task["task_id"],
            "external_agent": "external_reviewer",
            "status": "completed",
            "run_id": flow["run"]["run_id"],
            "message": "done",
            "metadata": {"signature": signature},
        },
    ).json()
    cards = client.get("/api/compatibility/a2a/agent-cards").json()
    events = client.get("/api/compatibility/a2a/tasks/%s/events" % task["task_id"]).json()
    entities = client.get("/api/world/entities", params={"external_id": "external_reviewer"}).json()

    assert imported["card"]["name"] == "external_reviewer"
    assert event["status"] == "running"
    assert callback["verification"]["verified"] is True
    assert any(item["card"]["name"] == "external_reviewer" for item in cards)
    assert len(events) >= 2
    assert any(item["entity_type"] == "agent" for item in entities)


def test_a2a_unsigned_and_failed_callback_are_recorded() -> None:
    client = TestClient(create_app())
    callback = client.post(
        "/api/compatibility/a2a/tasks/callback",
        json={
            "task_id": "task_failed_unsigned",
            "external_agent": "unsigned_agent",
            "status": "failed",
            "goal": "external task failed",
            "message": "failed remotely",
        },
    ).json()
    records = client.get("/api/runs/%s/records" % callback["run_id"]).json()

    assert callback["verification"]["verified"] is False
    assert any(item["record_type"] == "failure" for item in records)


def test_adapter_binding_probe_and_import_endpoints_remain_stable(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    binding = client.get("/api/compatibility/adapters/openai-agents/binding").json()
    probe = client.post("/api/compatibility/adapters/langgraph/probe").json()
    imported = client.post(
        "/api/compatibility/adapters/generic/import-run",
        json={
            "external_run_id": "generic_phase11_001",
            "goal": "Import generic external run in Phase 11.",
            "status": "completed",
            "final_answer": flow["run"]["final_answer"],
            "events": [
                {
                    "event_type": "evidence",
                    "phase": "verify",
                    "claim": flow["claim"]["text"],
                    "source_refs": [
                        {
                            "document_id": flow["document"]["document_id"],
                            "chunk_id": flow["chunks"][0]["chunk_id"],
                            "title": flow["document"]["title"],
                        }
                    ],
                    "evidence": {k: flow["evidence"][k] for k in ("quote", "confidence", "grounding_score")},
                }
            ],
        },
    ).json()

    assert binding["adapter_id"] == "openai-agents"
    assert binding["status"] in {"implemented", "degraded"}
    assert probe["status"] in {"implemented", "degraded"}
    assert imported["status"] == "completed"
    assert imported["run_id"]
    assert imported["record_ids"]


def test_phase11_legacy_paths_remain_untouched() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (root / relative_path).exists()
