def test_run_generates_context_packet_and_trace_metadata(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    trace = client.get("/api/runs/%s/trace" % run_id).json()
    packet = client.get("/api/context/runs/%s" % run_id).json()

    assert trace["context_packet_id"] == packet["context_packet_id"]
    assert packet["context_plan_id"]
    assert packet["goal_id"] == flow["goal"]["goal_id"]
    assert packet["run_id"] == run_id
    assert packet["world_snapshot_id"] == trace["world_snapshot_id"]
    source_types = {source["source_type"] for source in packet["sources"]}
    assert "document_chunk" in source_types
    assert "tool_output" in source_types
    assert "world_state_snapshot" in source_types
    assert packet["final_context"]
    assert packet["trace"]["selected_source_ids"]


def test_context_record_is_append_only_record(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    records = client.get("/api/runs/%s/records" % flow["run"]["run_id"]).json()

    context_records = [record for record in records if record["record_type"] == "context"]

    assert context_records
    assert all(record["immutable"] is True for record in context_records)
    assert context_records[-1]["content"]["context_packet_id"]


def test_runtime_budget_controls_the_actual_model_input_and_replay_is_separate(monkeypatch, phase1_state, live_ollama) -> None:

    from fastapi.testclient import TestClient

    from tests.os_flow_helpers import verify_inference
    from backend.app.context.context_engine import ContextEngine
    from backend.app.main import create_app

    original_plan = ContextEngine.create_runtime_plan

    def one_chunk(self, run, goal):
        plan = original_plan(self, run, goal)
        plan.budget.max_chunks = 1
        return plan

    monkeypatch.setattr(ContextEngine, "create_runtime_plan", one_chunk)
    with TestClient(create_app()) as client:
        kb = client.post("/api/knowledge-bases", json={"name": "Budget"}).json()["knowledge_base_id"]
        kept = "Alpha archive retains signed copies for 45 days."
        skipped = "Archive drafts carry OMITTED_MARKER."
        for name, text in (("signed.txt", kept), ("draft.txt", skipped)):
            response = client.post("/api/documents/upload", data={"knowledge_base_id": kb},
                                   files={"file": (name, text.encode(), "text/plain")})
            response.raise_for_status()
        goal = client.post("/api/goals", json={"goal": "How long does Alpha archive retain signed copies?", "knowledge_base_ids": [kb]}).json()
        run = client.post("/api/goals/%s/runs" % goal["goal_id"], json={}).json()
        assert run["status"] == "completed"
        trace = client.get("/api/runs/%s/trace" % run["run_id"]).json()
        packet = client.get("/api/context/runs/%s" % run["run_id"]).json()
        records = client.get("/api/runs/%s/records" % run["run_id"]).json()

    assert [item["chunk"]["text"] for item in trace["reranked_chunks"]] == [kept, skipped]
    assert [citation["snippet"] for citation in trace["citations"]] == [kept]
    call = verify_inference(records)
    before_chat, = [r["content"] for r in records if r["record_type"] == "context"]
    assert "OMITTED_MARKER" not in call["system_prompt"] + trace["raw_query"] + before_chat["final_context"]
    assert trace["raw_query"] == "How long does Alpha archive retain signed copies?"
    assert trace["final_context"] == packet["content"]["final_context"] == before_chat["final_context"] == "[1] " + kept
    assert packet["plan"] == before_chat["plan"]
    assert packet["context_packet_id"] == trace["context_packet_id"] == before_chat["context_packet_id"]
    inputs = packet["plan"]["sources"]
    assert [s["content"]["text"] for s in inputs if s["source_type"] == "document_chunk"] == [kept]
    assert {"tool_output", "world_state_snapshot", "evidence_record"} <= {s["source_type"] for s in inputs}
    assert packet["trace"]["selected_source_ids"] == [s["source_id"] for s in inputs]
    replay = [s for s in packet["sources"] if s["metadata"].get("replay_only")]
    assert {"claim", "evidence", "record_graph", "evidence_graph"} <= {s["source_type"] for s in replay}
    assert {s["source_id"] for s in replay}.isdisjoint(packet["trace"]["selected_source_ids"])


def test_runtime_tokens_source_slots_and_records_are_bounded() -> None:
    from backend.app.context.context_engine import ContextEngine
    from backend.app.schemas.context import ContextBudget
    from backend.app.schemas.document import DocumentChunk
    from backend.app.schemas.goal import GoalSpec
    from backend.app.schemas.rag import RetrievedChunk
    from backend.app.schemas.record import Record
    from backend.app.schemas.run import LoopRun
    from backend.app.schemas.world import WorldStateSnapshot

    engine = ContextEngine()
    goal = GoalSpec(raw_goal="Materials", user_intent="Materials")
    run = LoopRun(goal_id=goal.goal_id, iteration=2)
    plan = engine.create_runtime_plan(run, goal)
    chunks = [
        RetrievedChunk(chunk=DocumentChunk(document_id="doc", text=text, token_count=tokens), score=score)
        for text, tokens, score in (("first", 6, 1), ("oversized", 12, 0.9), ("third", 3, 0.8), ("fourth", 1, 0.7))
    ]
    plan.budget = ContextBudget(max_tokens=10, max_sources=4)
    assert engine.select_runtime_chunks(plan, chunks) == [chunks[0], chunks[2]]
    snapshot = WorldStateSnapshot(run_id=run.run_id, goal_id=goal.goal_id)
    records = [Record(run_id=run.run_id, goal_id=goal.goal_id, record_type=t) for t in ("decision", "failure")]
    packet = engine.build_runtime_packet(run, goal, chunks, [], "ignored", "search", records, [], snapshot, plan=plan)
    assert packet.final_context == "[1] first\n\n[2] third"
    assert packet.token_estimate == 9
    assert [s.source_type for s in packet.sources] == [
        "document_chunk", "document_chunk", "tool_output", "world_state_snapshot",
    ]
    retry = engine.create_runtime_plan(run, goal)
    retry.budget.max_records = 1
    empty = engine.build_runtime_packet(run, goal, [], [], "ignored", "search", records, [], snapshot, plan=retry)
    assert empty.final_context == empty.content["final_context"] == ""
    assert {s.source_type for s in empty.sources} == {"failure_record", "tool_output", "world_state_snapshot"}
