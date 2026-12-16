from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from backend.app.context.context_engine import ContextEngine
from backend.app.main import create_app
from backend.app.schemas.context import ContextBudget, ContextPlan, ContextSource
from backend.app.schemas.evaluation import EvalCase
from backend.app.schemas.goal import GoalConstraints, GoalSpec
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.run import LoopRun
from backend.app.storage.db import AppState


def test_context_engine_strategy_budget_conflict_and_compare() -> None:
    engine = ContextEngine()
    citation = ContextSource(
        source_type="citation",
        ref_id="cite_1",
        required=False,
        reason="citation",
        token_estimate=8,
        content={"snippet": "supported evidence"},
    )
    record = ContextSource(
        source_type="record",
        ref_id="record_1",
        required=False,
        reason="record",
        token_estimate=8,
        content={"text": "generic record"},
    )
    evidence_plan = ContextPlan(strategy="evidence_first", budget=ContextBudget(max_sources=2, max_tokens=100))
    evidence_packet = engine.build_packet(evidence_plan, [record, citation])

    required_chunk = ContextSource(
        source_type="document_chunk",
        ref_id="chunk_required",
        required=True,
        reason="required chunk",
        token_estimate=50,
        content={"text": "required"},
    )
    optional_evidence = ContextSource(
        source_type="evidence_record",
        ref_id="evidence_optional",
        required=False,
        reason="optional evidence",
        token_estimate=50,
        content={"text": "optional"},
    )
    budget_plan = ContextPlan(
        strategy="token_budget",
        budget=ContextBudget(max_sources=1, max_tokens=10),
        required_source_types=["document_chunk"],
    )
    budget_packet = engine.build_packet(budget_plan, [optional_evidence, required_chunk])

    stale_supported = ContextSource(
        source_type="evidence_record",
        ref_id="evidence_supported",
        required=False,
        reason="old support",
        freshness="stale",
        content={"claim_id": "claim_x", "status": "supported"},
    )
    contradicted = ContextSource(
        source_type="evidence_record",
        ref_id="evidence_contradicted",
        required=False,
        reason="contradiction",
        content={"claim_id": "claim_x", "status": "contradicted"},
    )
    conflict_packet = engine.build_packet(
        ContextPlan(strategy="evidence_first", budget=ContextBudget(max_sources=3, max_tokens=100)),
        [stale_supported, contradicted],
    )
    quality = engine.quality_report(conflict_packet)
    compare = engine.compare_packets(evidence_packet, budget_packet)

    assert evidence_packet.sources[0].source_type == "citation"
    assert [source.ref_id for source in budget_packet.sources] == ["chunk_required"]
    assert "source_skipped_by_budget:evidence_record:evidence_optional" in budget_packet.trace.warnings
    assert quality.stale_source_count == 1
    assert quality.conflicting_source_count == 1
    assert compare.added_source_refs == ["document_chunk:chunk_required"]


def test_failure_recovery_strategy_includes_failure_and_verification_records() -> None:
    with TemporaryDirectory() as tmp_dir:
        state = AppState(state_db_path="%s/state.sqlite3" % tmp_dir)
        goal = GoalSpec(
            raw_goal="Analyze insufficient evidence",
            user_intent="Analyze insufficient evidence",
            constraints=GoalConstraints(requires_evidence=True),
        )
        run = LoopRun(goal_id=goal.goal_id, iteration=2)
        verification = state.record_store.create(
            RecordCreateRequest(
                run_id=run.run_id,
                goal_id=goal.goal_id,
                record_type="verification",
                phase="verify",
                content={"eval_result": {"passed": False}},
            )
        )
        failure = state.record_store.create(
            RecordCreateRequest(
                run_id=run.run_id,
                goal_id=goal.goal_id,
                record_type="failure",
                phase="record",
                content={"missing_evidence": ["no citation"]},
            )
        )
        packet = ContextEngine().build_runtime_packet(
            run=run,
            goal=goal,
            chunks=[],
            citations=[],
            final_context="",
            tool_invocation_id=None,
            records=[verification, failure],
            depends_on=[verification.record_id, failure.record_id],
            world_snapshot=None,
        )

        assert packet.plan.strategy == "failure_recovery"
        assert [source.source_type for source in packet.sources][:2] == ["failure_record", "eval_result"]


def test_eval_case_crud_persists_across_appstate_restart() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_path = "%s/state.sqlite3" % tmp_dir
        state = AppState(state_db_path=db_path)
        eval_case = state.add_eval_case(
            EvalCase(
                name="Persistent run eval",
                target_type="run",
                target_id="run_persistent",
                must_include=["Wenda"],
            )
        )

        restarted = AppState(state_db_path=db_path)
        restored = restarted.get_eval_case(eval_case.eval_case_id)

        assert restored is not None
        assert restored.name == "Persistent run eval"
        assert restored.must_include == ["Wenda"]


def test_eval_suite_regression_model_and_context_strategy_api(live_ollama) -> None:
    client = TestClient(create_app())
    kb = client.post("/api/knowledge-bases", json={"name": "Phase 9 KB"}).json()
    document = client.post(
        "/api/documents/upload",
        data={
            "knowledge_base_id": kb["knowledge_base_id"],
            "text": "Wenda OS context strategy and eval suite can validate local evidence quality.",
        },
    ).json()
    chunks = client.get("/api/documents/%s/chunks" % document["document_id"]).json()
    goal = client.post(
        "/api/goals",
        json={
            "goal": "What can Wenda OS context strategy and eval suite validate?",
            "knowledge_base_ids": [kb["knowledge_base_id"]],
            "max_iterations": 2,
        },
    ).json()
    run = client.post("/api/goals/%s/runs" % goal["goal_id"], json={"max_iterations": 2}).json()

    eval_case = client.post(
        "/api/evals/cases",
        json={
            "name": "Run includes Wenda",
            "target_type": "run",
            "target_id": run["run_id"],
            "must_include": ["Wenda"],
            "min_grounding_score": 0.1,
        },
    ).json()
    suite = client.post(
        "/api/evals/suites",
        json={
            "name": "Phase 9 suite",
            "eval_case_ids": [eval_case["eval_case_id"]],
            "retrieval_eval_cases": [
                {
                    "knowledge_base_id": kb["knowledge_base_id"],
                    "query": "context strategy evidence",
                    "expected_chunk_ids": [chunks[0]["chunk_id"]],
                    "min_recall_at_k": 0.1,
                    "min_citation_coverage": 0.1,
                }
            ],
        },
    ).json()
    suite_run = client.post("/api/evals/suites/%s/runs" % suite["eval_suite_id"]).json()
    fetched_suite_run = client.get("/api/evals/suite-runs/%s" % suite_run["eval_suite_run_id"]).json()
    records = client.get("/api/runs/%s/records" % suite_run["run_id"]).json()
    regression = client.post(
        "/api/evals/regression-runs",
        json={"baseline_score": 0.9, "candidate_score": 0.4},
    ).json()
    model_compare = client.post(
        "/api/evals/models/compare",
        json={"prompt": "仅回复两个单词 Wenda OS", "must_include": ["Wenda OS"]},
    ).json()
    context_compare = client.post(
        "/api/evals/context-strategies/compare",
        json={"run_id": run["run_id"], "goal_id": goal["goal_id"], "strategies": ["evidence_first", "token_budget"]},
    ).json()
    quality = client.get("/api/context/runs/%s/quality" % run["run_id"]).json()

    assert suite_run["eval_suite_id"] == suite["eval_suite_id"]
    assert fetched_suite_run["eval_suite_run_id"] == suite_run["eval_suite_run_id"]
    assert len(suite_run["items"]) == 2
    assert any(record["record_type"] in {"verification", "failure"} for record in records)
    assert regression["result"]["passed"] is False
    assert "regression" in regression["result"]["risk_flags"]
    assert model_compare["best_provider"] is None
    assert model_compare["results"][0]["target_id"] == "ollama"
    assert model_compare["results"][0]["result"]["passed"]
    assert model_compare["results"][0]["metadata"]["model"] == live_ollama
    assert model_compare["results"][0]["metadata"]["usage"]["completion_tokens"] > 0
    assert len(context_compare["ranked_context_packet_ids"]) == 2
    assert quality["source_count"] >= 1


def test_compare_uses_only_configured_provider_and_keeps_inference_failures(monkeypatch, live_ollama) -> None:
    url = "/api/evals/models/compare"
    with TestClient(create_app()) as client:
        for invalid in ([], ["ollama", "ollama"]):
            assert client.post(url, json={"prompt": "test", "providers": invalid}).status_code == 422
        check = client.post(url, json={
            "prompt": "档案保存 30 天，再延长 7 天。只输出合计天数的阿拉伯数字。",
            "providers": ["unconfigured", "ollama", "other"], "must_include": ["37"],
        }).json()
        assert check["best_provider"] is None
        skipped, valid, other = check["results"]
        for item in (skipped, other):
            assert not item["result"]["passed"]
            assert item["result"]["reasons"] == ["provider_not_configured"]
            assert item["metadata"] == {"status": "skipped"}
        assert valid["target_id"] == "ollama" and valid["result"]["passed"]
        assert valid["metadata"]["model"] == live_ollama and valid["metadata"]["status"] == "completed"
        assert valid["metadata"]["content"].strip() == "37" and valid["metadata"]["usage"]["completion_tokens"] > 0
        monkeypatch.delenv("WENDA_KNOWLEDGE_MODEL")
        failure = client.post(url, json={"prompt": "offline"}).json()
        assert failure["request"]["providers"] == ["ollama"]
        assert failure["best_provider"] is None
        failed = failure["results"][0]
        assert failed["result"]["reasons"] == ["model_unavailable"]
        assert failed["metadata"]["status"] == "failed"
        assert "content" not in failed["metadata"]
        assert "WENDA_KNOWLEDGE_MODEL" in failed["metadata"]["error"]


def test_eval_case_api_crud() -> None:
    client = TestClient(create_app())
    created = client.post(
        "/api/evals/cases",
        json={"name": "CRUD eval", "target_type": "run", "must_include": ["Wenda"]},
    ).json()
    fetched = client.get("/api/evals/cases/%s" % created["eval_case_id"]).json()
    updated = client.patch(
        "/api/evals/cases/%s" % created["eval_case_id"],
        json={"name": "Updated CRUD eval", "must_not_include": ["forbidden"]},
    ).json()
    deleted = client.delete("/api/evals/cases/%s" % created["eval_case_id"]).json()
    missing = client.get("/api/evals/cases/%s" % created["eval_case_id"])

    assert fetched["name"] == "CRUD eval"
    assert updated["name"] == "Updated CRUD eval"
    assert updated["must_not_include"] == ["forbidden"]
    assert deleted["status"] == "deleted"
    assert missing.status_code == 404
