from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_default_eval_case_is_registered() -> None:
    client = TestClient(create_app())

    cases = client.get("/api/evals/cases").json()
    default_case = next(case for case in cases if case["eval_case_id"] == "eval_default_grounding")

    assert default_case["target_type"] == "run"
    assert default_case["min_grounding_score"] >= 0.6
    assert default_case["min_citation_coverage"] >= 0.5


def test_verification_record_links_eval_case_and_result(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    records = client.get("/api/runs/%s/records" % flow["run"]["run_id"]).json()
    verification = next(record for record in records if record["record_type"] == "verification")

    assert verification["content"]["eval_case_id"] == "eval_default_grounding"
    assert verification["content"]["eval_result"]["passed"] is True
    assert verification["content"]["eval_result"]["score"] >= 0.6


def test_model_unavailable_preserves_evidence_and_eval_without_grounding_retry(monkeypatch, phase1_state) -> None:

    monkeypatch.delenv("WENDA_KNOWLEDGE_MODEL", raising=False)
    with TestClient(create_app()) as client:
        kb = client.post("/api/knowledge-bases", json={"name": "Availability"}).json()["knowledge_base_id"]
        text = "Orchid backups are kept for 37 days."
        client.post("/api/documents/upload", data={"knowledge_base_id": kb, "text": text}).raise_for_status()
        goal = client.post("/api/goals", json={"goal": "Orchid backups", "knowledge_base_ids": [kb]}).json()
        run = client.post("/api/goals/%s/runs" % goal["goal_id"], json={"max_iterations": 3}).json()
        run_id = run["run_id"]
        trace = client.get("/api/runs/%s/trace" % run_id).json()
        assert trace == client.get("/api/rag-debug/runs/%s" % run_id).json()
        records = client.get("/api/runs/%s/records" % run_id).json()
        graph = client.get("/api/evidence/runs/%s" % run_id).json()
        (case,) = client.get("/api/evals/cases", params={"run_id": run_id}).json()
        (evaluation,) = client.get("/api/evals/runs/%s" % run_id).json()

    assert run["status"] == "failed"
    calls = [r["content"] for r in records if r["record_type"] == "model_invocation"]
    assert run["iteration"] == len(calls) == 1
    assert calls[0]["status"] == "failed" and "WENDA_KNOWLEDGE_MODEL" in calls[0]["error"]
    assert run["stop_condition"] == trace["metadata"]["stop_condition"] == "model_unavailable"
    assert "证据不足" not in run["final_answer"]
    assert trace["draft_answer"] == "" and trace["grounding_result"] is None
    assert trace["final_answer"] == run["final_answer"]
    assert trace["final_context"] == "[1] " + text
    assert not graph["claims"]
    assert [(e["evidence_type"], e["quote"]) for e in graph["evidence"]] == [("citation", text)]
    (verification,) = [r for r in records if r["record_type"] == "verification"]
    (failure,) = [r["content"] for r in records if r["record_type"] == "failure"]
    assert failure["failure_reason"] == "model_unavailable" and failure["will_retry"] is False
    assert verification["content"]["grounding"] is None
    assert case["target_id"] == evaluation["run_id"] == run_id
    assert case["eval_case_id"] == evaluation["eval_case_id"] == trace["metadata"]["eval_case_id"]
    assert evaluation["context_packet_id"] == trace["context_packet_id"]
    assert evaluation["verification_record_id"] == verification["record_id"]
    assert evaluation["eval_run_id"] == trace["metadata"]["eval_run_id"] == verification["content"]["eval_run_id"]
    assert evaluation["result"] == verification["content"]["eval_result"]
    assert evaluation["result"]["passed"] is False
    assert evaluation["result"]["reasons"] == ["model_unavailable"]
    assert evaluation["result"]["risk_flags"] == ["execution_failed"]


def test_case_thresholds_and_cost_limit_control_the_decision(phase1_state, live_ollama):
    import asyncio
    from backend.app.api.dependencies import get_loop_engine
    from backend.app.schemas.run import LoopRun
    from tests.phase1_http_demo import fetch

    with TestClient(create_app()) as client:
        kb = fetch(client, "knowledge-bases", json={"name": "Budget"})["knowledge_base_id"]
        fetch(client, "documents/upload", data={"knowledge_base_id": kb, "text": "Backups last 30 days."})
        goal = fetch(client, "goals", json={"goal": "How long do backups last?", "knowledge_base_ids": [kb]})
        path = f"goals/{goal['goal_id']}/runs"
        # A pre-existing spend above the cap tests the decision without attributing a fee to Ollama.
        pending = phase1_state.add_run(LoopRun(goal_id=goal["goal_id"], cost_used=0.25, max_cost=0.1))
        engine = get_loop_engine(phase1_state)
        run, trace = asyncio.run(engine.run(phase1_state.get_goal(goal["goal_id"]), pending))
        phase1_state.add_run(run)
        phase1_state.add_trace(trace)
        limited = fetch(client, f"runs/{run.run_id}")
        assert limited["cost_used"] == 0.25
        assert limited["stop_condition"] == "max_cost" and limited["iteration"] == 1
        result, = fetch(client, f"evals/runs/{limited['run_id']}")
        assert result["result"]["reasons"] == ["max_cost_exceeded"]
        phase1_state.get_eval_case("eval_default_grounding").must_not_include = ["30 days"]
        blocked = fetch(client, path, json={"max_iterations": 1})
        result, = fetch(client, f"evals/runs/{blocked['run_id']}")
        assert blocked["status"] == "failed" and result["result"]["reasons"] == ["forbidden_text"]
        case, = fetch(client, f"evals/cases?run_id={limited['run_id']}")
        assert case["must_not_include"] == []


def test_same_source_multiple_claims_and_independent_run_checks(phase1_state, live_ollama):
    from tests.os_flow_helpers import verify_inference
    from tests.phase1_http_demo import fetch

    input_hashes = []
    with TestClient(create_app()) as client:
        kb = fetch(client, "knowledge-bases", json={"name": "Retention"})["knowledge_base_id"]
        raw = b"Archive lasts 30 days.\nLogs last 7 days."
        fetch(client, "documents/upload", data={"knowledge_base_id": kb},
              files={"file": ("hidden-control-token.txt", raw, "text/plain")})
        goal = fetch(client, "goals", json={
            "goal": "How long do Archive and Logs each last? Quote both original lines separately.",
            "knowledge_base_ids": [kb],
        })
        path = f"goals/{goal['goal_id']}/runs"
        for checks, reason in (({"must_include": ["hidden-control-token"]}, "missing_required_text"),
                               ({"must_not_include": ["30 days"]}, "forbidden_text")):
            failed = fetch(client, path, json={"max_iterations": 1, **checks})
            assert failed["status"] == "failed" and reason in failed["failure_reason"]
            assert not fetch(client, f"evidence/runs/{failed['run_id']}")["claims"]
            call = verify_inference(fetch(client, f"runs/{failed['run_id']}/records"))
            input_hashes.append(call["messages_sha256"])
        complete = fetch(client, path, json={"must_include": ["30 days", "7 days"]})
        assert complete["status"] == "completed" and complete["final_answer"].count("hidden-control-token.txt") == 1
        call = verify_inference(fetch(client, f"runs/{complete['run_id']}/records"))
        assert input_hashes == [call["messages_sha256"]] * 2
        trace = fetch(client, f"runs/{complete['run_id']}/trace")
        assert "hidden-control-token" not in call["system_prompt"] + trace["raw_query"] + trace["final_context"]
        case, = fetch(client, f"evals/cases?run_id={complete['run_id']}")
        assert case["must_include"] == ["Citations", "30 days", "7 days"]
        graph = fetch(client, f"evidence/runs/{complete['run_id']}")
        assert len(graph["claims"]) == 2
        evidence, = graph["evidence"]
        assert set(evidence["metadata"]["claim_ids"]) == {cl["claim_id"] for cl in graph["claims"]}
        for claim in graph["claims"]:
            single = fetch(client, f"evidence/claims/{claim['claim_id']}")
            assert single["evidence"] == [evidence] and single["claims"] == [claim]
