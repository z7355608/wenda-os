from fastapi.testclient import TestClient

from backend.app.main import create_app
from tests.os_flow_helpers import create_os_demo_run


def test_sqlite_graph_database_receives_world_graph_writes(live_flow) -> None:
    flow = live_flow
    client = flow["client"]

    status = client.get("/api/world/graph-db/status").json()

    assert status["backend"] == "sqlite"
    assert status["persistent"] is True
    assert status["counts"]["graph_nodes"] > 0
    assert status["counts"]["graph_edges"] > 0
    assert status["counts"]["graph_claims"] > 0
    assert status["counts"]["graph_evidence"] > 0


def test_mcp_local_adapter_lists_resources_tools_and_invokes_safe_tool(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    records = client.get("/api/runs/%s/records" % flow["run"]["run_id"]).json()
    record_id = records[0]["record_id"]

    resources = client.get("/api/compatibility/mcp/resources").json()
    tools = client.get("/api/compatibility/mcp/tools").json()
    prompts = client.get("/api/compatibility/mcp/prompts").json()
    invocation = client.post(
        "/api/compatibility/mcp/tools/read_record/call",
        json={
            "run_id": flow["run"]["run_id"],
            "goal_id": flow["goal"]["goal_id"],
            "input": {"record_id": record_id},
        },
    ).json()

    assert resources["protocol"] == "mcp"
    assert any(item["uri"] == "wenda://world/entities" for item in resources["resources"])
    assert tools["protocol"] == "mcp"
    assert "read_record" in {tool["name"] for tool in tools["tools"]}
    assert prompts["protocol"] == "mcp"
    assert {"knowledge_goal_loop", "evidence_graph_review"} <= {prompt["name"] for prompt in prompts["prompts"]}
    assert invocation["status"] == "completed"
    assert invocation["output"]["record"]["record_id"] == record_id


def test_a2a_agent_card_exposes_wenda_os_capabilities() -> None:
    client = TestClient(create_app())

    status = client.get("/api/compatibility/a2a/status").json()
    card = client.get("/api/compatibility/a2a/agent-card").json()

    assert status["status"] == "ready"
    assert card["protocol"] == "a2a"
    assert card["name"] == "Wenda OS"
    assert "world_graph_query" in card["capabilities"]
    assert "skill_draft_generation" in card["capabilities"]


def test_skill_foundry_extracts_draft_skill_from_successful_run(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]

    skill = client.post(
        "/api/skills/from-run",
        json={
            "run_id": flow["run"]["run_id"],
            "name": "项目知识审计 Skill",
            "description": "从成功 run 提炼的项目分析技能草稿。",
        },
    ).json()
    listed = client.get("/api/skills").json()
    world_graph = client.get("/api/world/runs/%s/graph" % flow["run"]["run_id"]).json()

    assert skill["skill_id"].startswith("skill_")
    assert skill["status"] == "draft"
    assert skill["created_from_runs"] == [flow["run"]["run_id"]]
    assert "search_knowledge" in skill["required_tools"]
    assert "document_chunk" in skill["required_context"]
    assert skill["steps"]
    assert any(item["skill_id"] == skill["skill_id"] for item in listed)
    assert "skill" in {entity["entity_type"] for entity in world_graph["entities"]}
    assert "derived_from" in {relation["relation_type"] for relation in world_graph["relations"]}
