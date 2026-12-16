from tests.os_flow_helpers import create_os_demo_run


def test_world_api_filters_entities_and_relations(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    chunk_id = flow["chunks"][0]["chunk_id"]

    chunk_entities = client.get(
        "/api/world/entities",
        params={"entity_type": "chunk", "external_id": chunk_id},
    ).json()
    contains_relations = client.get(
        "/api/world/relations",
        params={"relation_type": "contains"},
    ).json()

    assert len(chunk_entities) == 1
    assert chunk_entities[0]["external_id"] == chunk_id
    assert all(relation["relation_type"] == "contains" for relation in contains_relations)


def test_world_api_filters_by_run_and_goal_without_leaking_other_runs(live_ollama) -> None:
    first = create_os_demo_run()
    second = create_os_demo_run(sample_text="闻达支持本地知识检索。")
    client = first["client"]

    first_run_entities = client.get(
        "/api/world/entities",
        params={"run_id": first["run"]["run_id"]},
    ).json()
    first_goal_entities = client.get(
        "/api/world/entities",
        params={"goal_id": first["goal"]["goal_id"]},
    ).json()
    first_run_relations = client.get(
        "/api/world/relations",
        params={"run_id": first["run"]["run_id"]},
    ).json()
    scoped_entity_ids = {entity["entity_id"] for entity in first_run_entities}
    scoped_external_ids = {entity["external_id"] for entity in first_run_entities}
    scoped_goal_external_ids = {entity["external_id"] for entity in first_goal_entities}

    assert first["run"]["run_id"] in scoped_external_ids
    assert first["goal"]["goal_id"] in scoped_goal_external_ids
    assert second["run"]["run_id"] not in scoped_external_ids
    assert second["goal"]["goal_id"] not in scoped_goal_external_ids
    assert first_run_relations
    assert all(
        relation["source_entity_id"] in scoped_entity_ids
        and relation["target_entity_id"] in scoped_entity_ids
        for relation in first_run_relations
    )


def test_run_world_graph_contains_operable_evidence_chain(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    graph = client.get("/api/world/runs/%s/graph" % run_id).json()

    entity_types = {entity["entity_type"] for entity in graph["entities"]}
    relation_types = {relation["relation_type"] for relation in graph["relations"]}
    assert {"goal", "run", "record", "claim", "evidence", "chunk", "context_packet"} <= entity_types
    assert "has_run" in relation_types
    assert "produces_record" in relation_types
    assert "supported_by" in relation_types
    assert "references_source" in relation_types
    assert graph["claims"]
    assert graph["evidence"]
    assert graph["summary"]["claim_count"] >= 1
    assert graph["summary"]["evidence_count"] >= 1

    snapshot = client.get("/api/world/runs/%s/snapshot" % run_id).json()
    assert snapshot["claim_ids"]
    assert snapshot["evidence_ids"]
    assert snapshot["record_ids"]


def test_goal_world_graph_does_not_require_unrelated_goal_ids(live_ollama) -> None:
    first = create_os_demo_run()
    second = create_os_demo_run(sample_text="闻达支持多用户访问。")
    client = first["client"]

    graph = client.get("/api/world/goals/%s/graph" % first["goal"]["goal_id"]).json()
    entity_external_ids = {entity["external_id"] for entity in graph["entities"]}

    assert first["goal"]["goal_id"] in entity_external_ids
    assert first["run"]["run_id"] in entity_external_ids
    assert second["goal"]["goal_id"] not in entity_external_ids
