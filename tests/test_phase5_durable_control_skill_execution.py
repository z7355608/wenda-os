import asyncio

from fastapi.testclient import TestClient

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.main import create_app
from backend.app.api.dependencies import get_loop_engine
from backend.app.core.config import settings
from backend.app.schemas.run import LoopRun
from backend.app.schemas.skill import SkillPackage
from backend.app.storage.db import AppState
from tests.os_flow_helpers import create_os_demo_run


def _verified_skill(client, run_id: str) -> dict:
    skill = client.post("/api/skills/from-run", json={"run_id": run_id, "name": "Executable Skill"}).json()
    eval_run = client.post("/api/skills/%s/eval-runs" % skill["skill_id"], json={}).json()
    assert eval_run["result"]["passed"] is True
    return client.post("/api/skills/%s/verify" % skill["skill_id"], json={"min_score": 0.8}).json()


def test_sqlite_state_survives_appstate_restart_for_core_objects(tmp_path, monkeypatch, live_ollama):
    monkeypatch.setattr(settings, "graph_db_path", str(tmp_path / "graph.sqlite"))
    db_path = str(tmp_path / "state.sqlite")
    state = AppState(state_db_path=db_path)
    try:
        goal = state.add_goal(GoalCompiler().compile("根据文档，旧版闻达的核心能力包括哪些？", ["kb_default"]))
        pending = state.add_run(LoopRun(goal_id=goal.goal_id, max_iterations=1))
        run, trace = asyncio.run(get_loop_engine(state).run(goal, pending))
        assert run.status == "completed" and "私有知识库" in run.final_answer
        state.add_run(run)
        state.add_trace(trace)
        skill = SkillPackage(name="Durable Skill", description="persisted", source_run_ids=[run.run_id])
        state.skill_store.add(skill)
        record = state.record_store.get(trace.metadata["model_record_id"])
        assert record.content["model"] == live_ollama and record.content["inference"]["eval_count"] > 0
        packet = state.get_context_packet_for_run(run.run_id)
    finally:
        state.graph_db.close()
    restarted = AppState(state_db_path=db_path)
    try:
        assert restarted.get_goal(goal.goal_id) == goal
        assert restarted.get_run(run.run_id) == run
        assert restarted.record_store.get(record.record_id) == record
        assert restarted.get_context_packet_for_run(run.run_id) == packet
        assert restarted.get_trace(run.run_id) == trace
        assert restarted.skill_store.get(skill.skill_id) == skill
    finally:
        restarted.graph_db.close()


def test_default_identity_world_entities_exist() -> None:
    client = TestClient(create_app())

    user = client.get("/api/world/entities", params={"entity_type": "user", "external_id": "user_local_default"}).json()
    workspace = client.get(
        "/api/world/entities",
        params={"entity_type": "workspace", "external_id": "workspace_local_default"},
    ).json()
    project = client.get("/api/world/entities", params={"entity_type": "project", "external_id": "project_default"}).json()

    assert user and workspace and project


def test_control_plane_scope_filters_runs_by_workspace_project(live_ollama) -> None:
    client = TestClient(create_app())
    headers_a = {"X-Wenda-Workspace": "workspace_a", "X-Wenda-Project": "project_a", "X-Wenda-User": "user_a"}
    headers_b = {"X-Wenda-Workspace": "workspace_b", "X-Wenda-Project": "project_b", "X-Wenda-User": "user_b"}

    goal_a = client.post("/api/goals", headers=headers_a, json={"goal": "Scoped A", "knowledge_base_ids": ["kb_default"]}).json()
    goal_b = client.post("/api/goals", headers=headers_b, json={"goal": "Scoped B", "knowledge_base_ids": ["kb_default"]}).json()
    run_a = client.post("/api/goals/%s/runs" % goal_a["goal_id"], json={"max_iterations": 1}).json()
    run_b = client.post("/api/goals/%s/runs" % goal_b["goal_id"], json={"max_iterations": 1}).json()

    scoped_a = client.get("/api/control/runs", headers=headers_a).json()
    scoped_b = client.get("/api/control/runs", headers=headers_b).json()

    assert run_a["run_id"] in {run["run_id"] for run in scoped_a}
    assert run_b["run_id"] not in {run["run_id"] for run in scoped_a}
    assert run_b["run_id"] in {run["run_id"] for run in scoped_b}


def test_control_plane_pause_resume_cancel_retry_and_dashboard(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    paused = client.post("/api/control/runs/%s/pause" % run_id).json()
    resumed = client.post("/api/control/runs/%s/resume" % run_id).json()
    queue = client.get("/api/control/queue").json()
    cancelled = client.post("/api/control/runs/%s/cancel" % run_id).json()
    retried = client.post("/api/control/runs/%s/retry" % run_id).json()
    dashboard = client.get("/api/control/dashboard").json()

    assert paused["status"] == "paused"
    assert resumed["status"] == "pending"
    assert run_id in {run["run_id"] for run in queue}
    assert cancelled["status"] == "cancelled"
    assert retried["status"] == "pending"
    assert dashboard["runs_by_status"]


def test_restricted_tool_creates_approval_and_dangerous_tool_remains_blocked(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]

    restricted = client.post(
        "/api/tools/invoke",
        json={"tool_name": "mcp_adapter", "run_id": flow["run"]["run_id"], "input": {"goal_id": flow["goal"]["goal_id"]}},
    ).json()
    dangerous = client.post(
        "/api/tools/invoke",
        json={"tool_name": "legacy_auto_script", "run_id": flow["run"]["run_id"], "input": {"goal_id": flow["goal"]["goal_id"]}},
    ).json()
    approvals = client.get("/api/approvals").json()

    assert restricted["status"] == "failed"
    assert dangerous["status"] == "failed"
    assert any(approval["action_ref"] == "mcp_adapter" and approval["status"] == "pending" for approval in approvals)
    assert not any(approval["action_ref"] == "legacy_auto_script" for approval in approvals)


def test_checkpoints_replay_fork_and_compare_are_available(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    checkpoints = client.get("/api/runs/%s/checkpoints" % run_id).json()
    replay = client.post("/api/runs/%s/replay" % run_id).json()
    forked = client.post(
        "/api/runs/%s/fork" % run_id,
        json={"checkpoint_id": checkpoints[-1]["checkpoint_id"], "reason": "test fork"},
    ).json()
    compared = client.get("/api/runs/compare", params={"left_run_id": run_id, "right_run_id": forked["run_id"]}).json()
    world_graph = client.get("/api/world/runs/%s/graph" % forked["run_id"]).json()

    phases = {checkpoint["phase"] for checkpoint in checkpoints}
    assert {"observe", "plan", "act", "verify", "record", "decide"} <= phases
    assert replay["deterministic"] is True
    assert replay["checkpoint_count"] == len(checkpoints)
    assert forked["metadata"]["forked_from_run_id"] == run_id
    assert compared["left_run_id"] == run_id
    assert "forked_from" in {relation["relation_type"] for relation in world_graph["relations"]}


def test_verified_skill_execution_creates_run_trace_records_and_world_graph(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    skill = _verified_skill(client, flow["run"]["run_id"])

    result = client.post(
        "/api/skills/%s/execute" % skill["skill_id"],
        json={"goal": "请再次根据项目文档总结闻达核心能力。", "max_iterations": 3},
    ).json()
    execution = client.get("/api/skill-executions/%s" % result["execution_id"]).json()
    executions = client.get("/api/skills/%s/executions" % skill["skill_id"]).json()
    records = client.get("/api/runs/%s/records" % result["run_id"]).json()
    trace = client.get("/api/runs/%s/trace" % result["run_id"]).json()
    world_graph = client.get("/api/world/runs/%s/graph" % result["run_id"]).json()

    assert result["status"] == "completed"
    assert "私有知识库" in trace["final_answer"] and "过时原因" not in trace["final_answer"]
    assert trace["draft_answer"].strip().count("[1]") == 1
    assert execution["execution_id"] == result["execution_id"]
    assert any(item["execution_id"] == result["execution_id"] for item in executions)
    assert any(record["record_type"] == "skill_execution" for record in records)
    assert trace["trace_id"] == result["trace_id"]
    assert "skill_execution" in {entity["entity_type"] for entity in world_graph["entities"]}
    assert "executes" in {relation["relation_type"] for relation in world_graph["relations"]}


def test_draft_skill_execution_is_rejected_and_restricted_skill_waits_for_approval(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    draft = client.post("/api/skills/from-run", json={"run_id": flow["run"]["run_id"], "name": "Draft Skill"}).json()

    rejected = client.post("/api/skills/%s/execute" % draft["skill_id"], json={})
    client.post(
        "/api/skills/%s/versions" % draft["skill_id"],
        json={"updates": {"required_tools": ["mcp_adapter"]}, "reason": "requires approval"},
    )
    eval_run = client.post("/api/skills/%s/eval-runs" % draft["skill_id"], json={}).json()
    verified = client.post("/api/skills/%s/verify" % draft["skill_id"], json={"min_score": 0.8}).json()
    waiting = client.post("/api/skills/%s/execute" % verified["skill_id"], json={"goal": flow["goal"]["raw_goal"]}).json()
    approved = client.post("/api/approvals/%s/approve" % waiting["approval_ids"][0], json={"reason": "ok"}).json()
    completed_execution = client.get("/api/skill-executions/%s" % waiting["execution_id"]).json()

    assert rejected.status_code == 400
    assert eval_run["result"]["passed"] is True
    assert waiting["status"] == "waiting_for_human"
    assert approved["status"] == "approved"
    assert completed_execution["status"] == "completed"


def test_legacy_paths_still_exist_after_phase5() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (root / relative_path).exists()
