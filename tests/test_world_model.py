from tests.os_flow_helpers import create_os_demo_run


def test_upload_and_run_register_world_entities_and_relations(live_flow) -> None:
    flow = live_flow
    client = flow["client"]

    entities = client.get("/api/world/entities").json()
    by_external_id = {entity["external_id"]: entity for entity in entities}

    assert flow["kb"]["knowledge_base_id"] in by_external_id
    assert flow["document"]["document_id"] in by_external_id
    assert flow["chunks"][0]["chunk_id"] in by_external_id
    assert flow["goal"]["goal_id"] in by_external_id
    assert flow["run"]["run_id"] in by_external_id
    assert any(entity["entity_type"] == "context_packet" for entity in entities)
    assert any(entity["entity_type"] == "world_state_snapshot" for entity in entities)

    relations = client.get("/api/world/relations").json()
    relation_types = {relation["relation_type"] for relation in relations}

    assert "has_run" in relation_types
    assert "contains" in relation_types
    assert "produces_record" in relation_types
    assert "references_evidence" in relation_types
    assert "supported_by" in relation_types
    assert "invokes_tool" in relation_types


def test_world_snapshot_for_run_is_available(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    snapshot = client.get("/api/world/runs/%s/snapshot" % run_id).json()

    assert snapshot["run_id"] == run_id
    assert snapshot["goal_id"] == flow["goal"]["goal_id"]
    assert snapshot["entity_ids"]
    assert snapshot["relation_ids"]


def test_repeated_goal_shares_sources_without_sharing_run_artifacts(live_ollama):
    flow = create_os_demo_run()
    client = flow["client"]
    first = flow["run"]["run_id"]
    second = client.post("/api/goals/%s/runs" % flow["goal"]["goal_id"], json={}).json()["run_id"]
    first_records = {r["record_id"] for r in client.get(f"/api/runs/{first}/records").json()}
    graph = client.get(f"/api/world/runs/{second}/graph").json()
    snapshot = client.get(f"/api/world/runs/{second}/snapshot").json()
    assert graph["claims"] and all(c["run_id"] == second for c in graph["claims"])
    assert not first_records.intersection(snapshot["record_ids"])
    assert first not in {e["external_id"] for e in graph["entities"]}
    assert flow["chunks"][0]["chunk_id"] in {e["external_id"] for e in graph["entities"]}
    assert set(snapshot["entity_ids"]) == {e["entity_id"] for e in graph["entities"]}
    assert set(snapshot["relation_ids"]) == {e["relation_id"] for e in graph["relations"]}
    assert {r["run_id"] for r in graph["records"]} == {second}
    for run_id in (first, second):
        case = client.get(f"/api/evals/cases?run_id={run_id}").json()[0]
        assert case["target_id"] == run_id
        assert client.patch("/api/evals/cases/" + case["eval_case_id"], json={"name": "overwrite"}).status_code == 409
