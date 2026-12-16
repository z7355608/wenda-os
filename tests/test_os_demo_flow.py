from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_complete_os_demo_flow_over_public_api(live_ollama) -> None:
    client = TestClient(create_app())

    manifest = client.get("/api/os/manifest").json()
    assert manifest["name"] == "Wenda OS Kernel MVP"

    kb = client.post(
        "/api/knowledge-bases",
        json={"name": "OS Demo KB", "description": "Full OS demo"},
    ).json()
    text = (
        "闻达 OS 的 Phase 1 保留旧项目并新增本地优先 Agent OS 骨架。"
        "旧闻达核心能力包括私有知识库、多模型调用、Auto 脚本、对话历史和内网部署。"
        "过时原因包括缺少 append-only Record、缺少真实 citation、缺少 grounding 检查和工具治理。"
    )
    document = client.post(
        "/api/documents/upload",
        data={"knowledge_base_id": kb["knowledge_base_id"], "text": text},
    ).json()
    chunks = client.get("/api/documents/%s/chunks" % document["document_id"]).json()
    assert chunks
    assert "旧闻达核心能力" in chunks[0]["text"]

    goal = client.post(
        "/api/goals",
        json={
            "goal": "请根据已上传项目文档，分析这个项目的核心能力和过时原因。",
            "knowledge_base_ids": [kb["knowledge_base_id"]],
            "max_iterations": 3,
        },
    ).json()
    run = client.post(
        "/api/goals/%s/runs" % goal["goal_id"],
        json={"max_iterations": 3},
    ).json()

    assert run["status"] == "completed"
    assert "Citations:" in run["final_answer"]

    records = client.get("/api/runs/%s/records" % run["run_id"]).json()
    trace = client.get("/api/runs/%s/trace" % run["run_id"]).json()
    rag_debug = client.get("/api/rag-debug/runs/%s" % run["run_id"]).json()
    context = client.get("/api/context/runs/%s" % run["run_id"]).json()
    snapshot = client.get("/api/world/runs/%s/snapshot" % run["run_id"]).json()

    assert {record["record_type"] for record in records} >= {
        "goal",
        "retrieval",
        "tool_invocation",
        "model_invocation",
        "evidence",
        "verification",
        "decision",
        "context",
    }
    assert trace["raw_retrieved_chunks"]
    assert trace["citations"]
    assert trace["grounding_result"]["passed"] is True
    assert trace["context_packet_id"] == context["context_packet_id"]
    assert trace["world_snapshot_id"] == snapshot["snapshot_id"]
    assert rag_debug["trace_id"] == trace["trace_id"]


def test_os_demo_failure_flow_keeps_context_snapshot_and_failure_record(live_ollama) -> None:
    client = TestClient(create_app())
    kb = client.post(
        "/api/knowledge-bases",
        json={"name": "OS Empty KB", "description": "Failure demo"},
    ).json()
    goal = client.post(
        "/api/goals",
        json={
            "goal": "请根据不存在的项目文档分析证据不足场景。",
            "knowledge_base_ids": [kb["knowledge_base_id"]],
            "max_iterations": 3,
        },
    ).json()
    run = client.post(
        "/api/goals/%s/runs" % goal["goal_id"],
        json={"max_iterations": 3},
    ).json()

    assert run["status"] == "failed"
    assert "证据不足" in run["final_answer"]

    records = client.get("/api/runs/%s/records" % run["run_id"]).json()
    record_types = [record["record_type"] for record in records]
    assert "failure" in record_types
    assert "decision" in record_types
    assert "context" in record_types
    assert client.get("/api/context/runs/%s" % run["run_id"]).status_code == 200
    assert client.get("/api/world/runs/%s/snapshot" % run["run_id"]).status_code == 200


def test_phase1_file_upload_and_nonmatching_query(phase1_state, live_ollama):
    from tests.phase1_http_demo import run_demo

    state = phase1_state
    with TestClient(create_app()) as client:
        receipt = run_demo(client)
        success = receipt["success"]
        resources = {(r["resource_type"], r["resource_id"]) for r in client.get("/api/os/resources").json()}
        assert all(("record", r["record_id"]) in resources for r in success["records"])
        assert ("trace", success["trace"]["trace_id"]) in resources
        assert state.kernel.state.read_state(success["run"]["run_id"])["trace_id"] == success["trace"]["trace_id"]


def test_source_change_and_wrong_number_are_observable(phase1_state, live_ollama):
    from backend.app.rag_doctor.grounding_checker import GroundingChecker
    from backend.app.schemas.rag import Citation
    from tests.phase1_http_demo import fetch

    with TestClient(create_app()) as client:
        runs = []
        for value in (37, 58):
            kb = fetch(client, "knowledge-bases", json={"name": "Policy"})["knowledge_base_id"]
            text = ("Header only.\n" * 100) + f"Orchid retention is {value} days."
            doc = fetch(client, "documents/upload", data={"knowledge_base_id": kb},
                        files={"file": ("policy.txt", text.encode(), "text/plain")})
            chunks = fetch(client, f"documents/{doc['document_id']}/chunks")
            assert len(chunks) > 1
            goal = fetch(client, "goals", json={"goal": "How long is Orchid retention?", "knowledge_base_ids": [kb]})
            path = f"goals/{goal['goal_id']}/runs"
            run = fetch(client, path, json={})
            graph = fetch(client, f"evidence/runs/{run['run_id']}")
            assert graph["evidence"][0]["source_chunk_id"] == chunks[-1]["chunk_id"]
            assert graph["claims"][0]["text"] == f"Orchid retention is {value} days."
            assert graph["claims"][0]["text"] in run["final_answer"]
            runs.append(run)
        assert "37 days" not in runs[1]["final_answer"]

        # Cross-check the real earlier output against the new source without substituting a provider.
        prior = fetch(client, f"runs/{runs[0]['run_id']}/trace")["draft_answer"]
        current = fetch(client, f"runs/{runs[1]['run_id']}/trace")
        checker = GroundingChecker()
        sources = [Citation.model_validate(c) for c in current["citations"]]
        assert sources and not checker.matched_claims(prior, sources)
        assert "unmatched_excerpt" in checker.check_excerpts(prior, sources).reasons
        # Actual retries with an impossible criterion must never create a supported claim.
        wrong = fetch(client, path, json={"must_include": ["37 days"]})
        trace = fetch(client, f"runs/{wrong['run_id']}/trace")
        graph = fetch(client, f"evidence/runs/{wrong['run_id']}")
        assert wrong["status"] == "failed" and wrong["iteration"] == 2
        assert trace["citations"] and "missing_required_text" in wrong["failure_reason"]
        assert all(c["claim_type"] != "answer" for c in graph["claims"])
        assert all(not e["claim_id"] for e in graph["evidence"] if e["evidence_type"] == "citation")
