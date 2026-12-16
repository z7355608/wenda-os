import pytest

from backend.app.evolution import experiments
from backend.app.evolution.benchmark import HOLDOUT, errors
from backend.app.evolution.experiments import Feedback, freeze_feedback, load_policy, run_trial
from backend.app.storage.persistent_store import SQLiteStateStore


def test_evolution_strictly_improves_and_pins_versions(tmp_path):
    store = SQLiteStateStore(str(tmp_path / "state.sqlite"))
    parent = "baseline"
    for n in range(3):
        trial = run_trial(store, str(n), parent, None)
        assert trial["decision"] == "accepted"
        assert set(trial["errors_after"]) < set(trial["errors_before"])
        assert run_trial(store, str(n), parent, None) == trial
        parent = trial["version"]
    restored = SQLiteStateStore(store.path)
    assert not errors(load_policy(restored, parent), HOLDOUT)
    assert errors(load_policy(restored, "baseline"), HOLDOUT)
    assert run_trial(restored, "stop", parent, None)["decision"] == "no_candidate"
    with pytest.raises(ValueError):
        load_policy(restored, "stop")


def test_reject_candidate_with_no_holdout_improvement(tmp_path, monkeypatch):
    store = SQLiteStateStore(str(tmp_path / "state.sqlite"))
    monkeypatch.setattr(experiments, "HOLDOUT", (HOLDOUT[2],))
    trial = run_trial(store, "rejected", "baseline", None)
    assert trial["decision"] == "rejected"
    assert trial["version"] == "baseline"


def test_feedback_is_reviewed_trace_data_not_model_labels(tmp_path, live_flow):
    store = SQLiteStateStore(str(tmp_path / "state.sqlite"))
    run = live_flow["run"]
    trace = live_flow["client"].get(f"/api/runs/{run['run_id']}/trace").json()
    store.save_payload("rag_trace", trace["trace_id"], trace)
    store.save_payload("run", run["run_id"], run)
    raw = dict(trace_id=trace["trace_id"], answer=trace["draft_answer"],
               snippets=[c["snippet"] for c in trace["citations"]], expected=True)
    feedback = Feedback.model_validate({"cases": [raw]})
    key = freeze_feedback(store, feedback)
    assert key == freeze_feedback(store, feedback)
    assert run_trial(store, "local-example", "baseline", key)["feedback_id"] == key
    with pytest.raises(ValueError, match="does not match"):
        freeze_feedback(store, Feedback.model_validate({"cases": [dict(raw, answer="different")]}))
    store.save_payload("run", run["run_id"], dict(run, workspace_id="other"))
    with pytest.raises(ValueError, match="local default"):
        freeze_feedback(store, feedback)


def test_goal_api_uses_pinned_version_and_can_roll_back(tmp_path, monkeypatch, live_ollama):
    from fastapi.testclient import TestClient
    from backend.app.api import goals
    from backend.app.core.config import settings
    from backend.app.main import app
    from backend.app.storage.db import AppState

    monkeypatch.setattr(settings, "graph_db_path", str(tmp_path / "graph.sqlite"))
    state = AppState(str(tmp_path / "state.sqlite"))
    monkeypatch.setattr(goals, "get_state", lambda: state)
    from backend.app.knowledge.ingestion import IngestionService
    IngestionService(state.file_store).ingest_bytes("kb_default", "backups.txt", b"Backups are stored locally.")
    with TestClient(app) as client:
        goal_id = client.post("/api/goals", json={"goal": "According to the document, where are backups stored?"}).json()["goal_id"]
        path = f"/api/goals/{goal_id}/runs"
        version = run_trial(state.persistent_store, "trial:1", "baseline", None)["version"]
        assert client.post(path, json={"grounding_policy_version": "unknown"}).status_code == 422
        # The document says nothing about a deadline. Neither policy may accept a missing term.
        check = {"must_include": ["after 30 days"], "max_iterations": 1}
        checked = client.post(path, json=dict(check, grounding_policy_version=version)).json()
        baseline = client.post(path, json=dict(check, grounding_policy_version="baseline")).json()
        assert baseline["status"] == "failed" and "missing_required_text" in baseline["failure_reason"]
        assert checked["status"] == "failed"
        trace = state.get_trace(checked["run_id"])
        assert trace.citations and trace.final_answer == checked["final_answer"]
        assert trace.metadata["grounding_policy_version"] == version
        assert all(c.claim_type != "answer" for c in state.world_store.list_claims(run_id=checked["run_id"]))
        evidence = [r for r in state.record_store.list_by_run(checked["run_id"]) if r.record_type == "evidence"]
        assert evidence and all(r.source_refs and not r.supports for r in evidence)
        assert client.post(path, json={"grounding_policy_version": "baseline"}).json()["status"] == "completed"
