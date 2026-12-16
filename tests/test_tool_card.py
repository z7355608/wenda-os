from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_public_tools_return_safe_tool_cards_only() -> None:
    client = TestClient(create_app())

    tools = client.get("/api/tools").json()

    assert tools
    assert all(tool["permission_level"] == "safe" for tool in tools)
    assert all("public_api" in tool["allowed_callers"] for tool in tools)
    assert all(tool["tool_id"].startswith("tool_") for tool in tools)
    names = {tool["name"] for tool in tools}
    assert "search_knowledge" in names
    assert "write_record" not in names
    assert "legacy_auto_script" not in names
    assert "mcp_adapter" not in names


def test_loop_engine_internal_tool_call_writes_tool_invocation_record(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    records = client.get("/api/runs/%s/records" % flow["run"]["run_id"]).json()

    tool_records = [record for record in records if record["record_type"] == "tool_invocation"]

    assert tool_records
    assert any(record["content"]["tool_name"] == "search_knowledge" for record in tool_records)
    assert any(record["content"]["caller"] == "loop_engine" for record in tool_records)


def test_public_tool_invoke_rejects_internal_dangerous_and_unknown_tools() -> None:
    client = TestClient(create_app())

    internal = client.post(
        "/api/tools/invoke",
        json={"tool_name": "write_record", "run_id": "run_tool_card", "input": {"goal_id": "goal_tool_card"}},
    ).json()
    dangerous = client.post(
        "/api/tools/invoke",
        json={"tool_name": "legacy_auto_script", "run_id": "run_tool_card", "input": {"goal_id": "goal_tool_card"}},
    ).json()
    unknown = client.post(
        "/api/tools/invoke",
        json={"tool_name": "unknown_tool", "run_id": "run_tool_card", "input": {"goal_id": "goal_tool_card"}},
    ).json()

    assert internal["status"] == "failed"
    assert "not public safe" in internal["error"]
    assert dangerous["status"] == "failed"
    assert "dangerous tool is blocked" in dangerous["error"]
    assert unknown["status"] == "failed"
    assert "unknown tool" in unknown["error"]


def test_phase1_internal_tools_write_and_link_real_artifacts(monkeypatch, phase1_state) -> None:
    from backend.app.api.dependencies import get_tool_executor
    from backend.app.schemas.goal import GoalSpec
    from backend.app.schemas.run import LoopRun

    state = phase1_state
    goal = state.add_goal(GoalSpec(user_intent="Verify origin", raw_goal="Verify origin"))
    run = state.add_run(LoopRun(goal_id=goal.goal_id))
    executor = get_tool_executor(state)
    written = executor.invoke_internal(
        "write_record", run.run_id, goal.goal_id,
        {"record_type": "decision", "content": {"decision": "verify source A"}},
    )
    assert written.status == "completed"
    record_id = written.output["record"]["record_id"]
    assert state.record_store.get(record_id).content["decision"] == "verify source A"
    captured = executor.invoke_internal("create_world_snapshot", run.run_id, goal.goal_id, {}, caller="kernel")
    assert captured.status == "completed"
    snapshot = state.world_store.get_snapshot_for_run(run.run_id)
    assert snapshot.snapshot_id == captured.output["world_snapshot_id"]
    assert record_id in snapshot.record_ids
    built = executor.invoke_internal("create_context_packet", run.run_id, goal.goal_id, {})
    assert built.status == "completed"
    packet = state.context_store.get_packet(built.output["context_packet_id"])
    assert packet.world_snapshot_id == snapshot.snapshot_id
    assert any(s.source_type == "decision_record" and s.ref_id == record_id for s in packet.sources)
    records = state.record_store.list_by_run(run.run_id)
    assert any(r.record_type == "context" and r.content["context_packet_id"] == packet.context_packet_id for r in records)
    ids = {item.tool_invocation_id for item in (written, captured, built)}
    assert {r.content["tool_invocation_id"] for r in records if r.record_type == "tool_invocation"} == ids
    run_entity = state.world_store.get_entity_by_external("run", run.run_id)
    invoked = state.world_store.list_relations(relation_type="invokes_tool", source_entity_id=run_entity.entity_id)
    assert {edge.target_entity_id for edge in invoked} == {
        state.world_store.get_entity_by_external("tool_invocation", key).entity_id for key in ids
    }
    assert any(event.event_type == "permission.checked" and event.source == "kernel" and event.payload["allowed"]
               for event in state.kernel.events)


def test_phase1_denials_leave_redacted_audit_and_no_internal_effects(monkeypatch, phase1_state) -> None:
    state = phase1_state
    blocked = ("write_record", "create_world_snapshot", "create_context_packet", "legacy_auto_script", "mcp_adapter", "missing")
    with TestClient(create_app()) as client:
        assert {card["name"] for card in client.get("/api/tools").json()} == {
            "search_knowledge", "read_record", "read_document_chunk",
        }
        for name in blocked:
            invocation = client.post("/api/tools/invoke", json={
                "tool_name": name, "run_id": "run_blocked",
                "input": {"goal_id": "goal_blocked", "caller": "kernel", "token": "test-value-to-redact"},
            }).json()
            assert invocation["status"] == "failed"
            assert invocation["input"]["token"] == "[REDACTED]"
            audits = client.get("/api/tools/invocations/%s/audit" % invocation["tool_invocation_id"]).json()
            assert audits and all(row["redacted_input"]["token"] == "[REDACTED]" for row in audits)
    records = state.record_store.list_by_run("run_blocked")
    assert {r.content["tool_name"] for r in records if r.record_type == "tool_invocation"} == set(blocked)
    assert all(r.record_type in {"tool_invocation", "trust_audit"} for r in records)
    assert state.context_store.get_packet_for_run("run_blocked") is None
    assert state.world_store.get_snapshot_for_run("run_blocked") is None
    checks = [event for event in state.kernel.events if event.event_type == "permission.checked"]
    assert {event.target for event in checks if not event.payload["allowed"]} == {"tool:" + name for name in blocked}
    assert "test-value-to-redact" not in str(state.kernel.resource_registry.list_resources())


def test_kernel_denial_prevents_dispatch_even_for_allowed_caller(monkeypatch, phase1_state) -> None:
    from backend.app.api.dependencies import get_tool_executor

    state = phase1_state
    monkeypatch.setattr(state.kernel.permissions, "check_permission", lambda actor, action, resource: False)
    result = get_tool_executor(state).invoke_internal("write_record", "run_denied", "goal_denied", {
        "record_type": "decision", "content": {"decision": "should not run"},
    })
    assert result.status == "failed"
    records = state.record_store.list_by_run("run_denied")
    assert not any(r.record_type == "decision" for r in records)
    assert any(r.record_type == "tool_invocation" and r.content["status"] == "failed" for r in records)


def test_external_tool_cannot_replace_internal_card(monkeypatch, phase1_state) -> None:
    from backend.app.core.config import settings

    state = phase1_state
    # The registration endpoint belongs to the later local profile. Keep
    # the isolated stores when enabling that route.
    monkeypatch.setattr(settings, "deployment_profile", "local")
    original = state.tool_specs["write_record"]
    with TestClient(create_app()) as client:
        response = client.post("/api/tools/register-external", json={
            "name": "write_record", "description": "duplicate", "capability": "duplicate",
            "permission_level": "safe", "allowed_callers": ["public_api"],
        })
        assert response.status_code == 409
        assert state.tool_specs["write_record"] is original
        assert original.permission_level == "internal"
        assert client.post("/api/tools/invoke", json={
            "tool_name": "write_record", "run_id": "run_duplicate", "input": {},
        }).json()["status"] == "failed"
