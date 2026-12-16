from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_successful_run_exposes_claim_to_evidence_mapping(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_id = flow["run"]["run_id"]

    trace = client.get("/api/runs/%s/trace" % run_id).json()
    graph = client.get("/api/evidence/runs/%s" % run_id).json()

    assert trace["metadata"]["claim_ids"]
    assert trace["metadata"]["evidence_ids"]
    assert trace["metadata"]["record_graph_id"] == "record_graph_%s" % run_id
    assert trace["metadata"]["evidence_graph_id"] == "evidence_graph_%s" % run_id
    assert trace["metadata"]["world_graph_summary"]["claim_count"] >= 1
    assert graph["claims"]
    assert graph["evidence"]
    assert graph["graph_id"] == trace["metadata"]["evidence_graph_id"]
    answer_claim = graph["claims"][0]
    citation_evidence = graph["evidence"][0]
    assert answer_claim["claim_type"] == "answer"
    assert answer_claim["supported_by"]
    assert citation_evidence["evidence_type"] == "citation"
    assert citation_evidence["source_chunk_id"]
    assert citation_evidence["quote"]
    relation_types = {relation["relation_type"] for relation in graph["relations"]}
    assert "supported_by" in relation_types
    assert "references_source" in relation_types


def test_claim_evidence_endpoint_returns_single_claim_graph(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    run_graph = client.get("/api/evidence/runs/%s" % flow["run"]["run_id"]).json()
    claim_id = run_graph["claims"][0]["claim_id"]

    claim_graph = client.get("/api/evidence/claims/%s" % claim_id).json()

    assert [claim["claim_id"] for claim in claim_graph["claims"]] == [claim_id]
    assert all(item["claim_id"] == claim_id for item in claim_graph["evidence"])


def test_grounding_failure_generates_failure_claim_and_failure_evidence(live_ollama) -> None:
    client = TestClient(create_app())
    kb = client.post(
        "/api/knowledge-bases",
        json={"name": "Phase 2 Empty KB", "description": "Failure evidence graph"},
    ).json()
    goal = client.post(
        "/api/goals",
        json={
            "goal": "请根据不存在的项目文档分析证据不足场景。",
            "knowledge_base_ids": [kb["knowledge_base_id"]],
            "max_iterations": 3,
        },
    ).json()
    run = client.post("/api/goals/%s/runs" % goal["goal_id"], json={"max_iterations": 3}).json()

    assert run["status"] == "failed"

    trace = client.get("/api/runs/%s/trace" % run["run_id"]).json()
    evidence_graph = client.get("/api/evidence/runs/%s" % run["run_id"]).json()
    failure_claims = [claim for claim in evidence_graph["claims"] if claim["claim_type"] == "failure"]
    failure_evidence = [item for item in evidence_graph["evidence"] if item["evidence_type"] == "failure"]

    assert trace["metadata"]["claim_ids"]
    assert trace["metadata"]["evidence_ids"]
    assert trace["metadata"]["record_graph_id"] == "record_graph_%s" % run["run_id"]
    assert trace["metadata"]["evidence_graph_id"] == "evidence_graph_%s" % run["run_id"]
    assert failure_claims
    assert failure_claims[0]["source_record_ids"]
    assert failure_evidence
    assert failure_evidence[0]["source_record_id"]
    assert "证据不足" in failure_claims[0]["text"]
