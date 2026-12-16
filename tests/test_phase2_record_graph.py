def test_record_graph_restores_run_decision_dag(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    graph = client.get("/api/records/runs/%s/graph" % run_id).json()

    trace = client.get("/api/runs/%s/trace" % run_id).json()
    record_types = {record["record_type"] for record in graph["records"]}
    edge_types = {edge["relation_type"] for edge in graph["edges"]}
    assert graph["graph_id"] == trace["metadata"]["record_graph_id"]
    assert {"goal", "retrieval", "context", "model_invocation", "evidence", "verification", "decision"} <= record_types
    assert "depends_on" in edge_types
    assert "supports" in edge_types
    assert graph["root_record_ids"]
    assert graph["terminal_record_ids"]


def test_context_packet_references_record_graph_nodes(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    context_packet = client.get("/api/context/runs/%s" % run_id).json()
    source_types = {source["source_type"] for source in context_packet["sources"]}
    record_sources = [source for source in context_packet["sources"] if source["source_type"] == "record"]

    assert "record" in source_types
    assert "claim" in source_types
    assert "evidence" in source_types
    assert "record_graph" in source_types
    assert "evidence_graph" in source_types
    assert record_sources
    assert all(source["ref_id"].startswith("record_") for source in record_sources)
    assert context_packet["content"]["record_graph_id"] == "record_graph_%s" % run_id
    assert context_packet["content"]["evidence_graph_id"] == "evidence_graph_%s" % run_id
