"""Exercise the real local adapter on a disposable quote and isolated ledgers."""
import json
import shutil
import sqlite3
from contextlib import closing

import pytest

from backend.app.trajectory.dataset import export, review, set_rights, tokenize_example, validate
from backend.app.trajectory.gateway import LocalModel
from backend.app.trajectory.ledger import Ledger
from backend.app.trajectory.register import register
from backend.app.trajectory.report import inspect_answer, summarize, write_report
from backend.app.trajectory.runner import parse, run_pair
from backend.app.trajectory.tasks import QuoteTask, RestoreTask, canonical, snapshot
from backend.app.trust.secret_redactor import SecretRedactor


@pytest.fixture(scope="session")
def quote_pair(tmp_path_factory, live_ollama):
    # Repeat one actual model twice. These checks concern input equality, not a model ranking.
    folder = tmp_path_factory.mktemp("quote-run") / "pair"
    ledger = run_pair(folder, QuoteTask(), {s: LocalModel(live_ollama) for s in ("left", "right")})
    events = ledger.events()
    assert not [e for e in events if e["kind"] == "unavailable"]
    for e in events:
        if e["kind"] == "response":
            usage = e["usage"]
            assert usage["provider"] == "ollama" and usage["reported_model"] == live_ollama
            assert usage["done_reason"] == "stop" and usage["tokens"]["completion_tokens"] > 0
    return folder


@pytest.fixture
def pair(tmp_path, quote_pair):
    # Copy the completed run for independent ledger mutation, never to answer a new request.
    return Ledger(shutil.copytree(quote_pair, tmp_path / "pair"))


def response(pair, side, phase):
    rows = [e for e in pair.events() if e.get("side") == side and e.get("phase") == phase and e["kind"] == "response"]
    return rows[-1]["seq"]


def test_separate_format_evidence_and_same_state(pair):
    report = summarize(pair)
    left, right = [report["sides"][s]["phases"] for s in ("left", "right")]
    assert left["same_evidence"]["input_hash"] == right["same_evidence"]["input_hash"]
    for phase in [left, right]:
        diag = phase["same_evidence"]
        assert diag["response"] and diag["status"] == "verdict"
        assert diag["protocol"] in ("valid", "nonconforming_wrapper", "invalid")
        if diag["protocol"] == "valid":
            assert diag["checks"] == diag["recorded_checks"]
        else:
            assert set(diag["recorded_checks"].values()) == {"invalid"}
        assert diag["protocol"] in write_report(pair).read_text()
    divergence = report["first_shared_divergence"]
    if divergence:
        a, b = (divergence["decisions"][s] for s in ("left", "right"))
        assert (a["choice"], a["wire"]) != (b["choice"], b["wire"])
    assert all("2900" not in str(e["messages"]) for e in pair.events()
               if e["kind"] == "request" and not e["visible"])
    assert all("reasoning_content" not in e and "thinking" not in e for e in pair.events())
    assert "Model A" in write_report(pair, blind=True, swap=True).read_text()


def test_wire_protocol_rejects_wrappers_and_duplicate_keys():
    action = canonical({"tool": "run_probe", "arguments": {}})
    wrapped = "```json\n" + action + "\n```"
    assert inspect_answer(wrapped) == (parse(action), "nonconforming_wrapper")
    with pytest.raises(ValueError):
        parse(wrapped)
    with pytest.raises(ValueError):
        parse('{"tool":"read_brief","tool":"run_probe","arguments":{}}')


def test_verified_export_and_revocation(pair, tmp_path):
    left = response(pair, "left", "same_evidence")
    right = response(pair, "right", "same_evidence")
    with pytest.raises(ValueError, match="no reviewed"):
        export(pair, tmp_path / "denied")
    # Exercise the explicit correction path only on this disposable test problem.
    probe = next(e["observed"] for e in pair.events() if e["kind"] == "oracle")
    truth = QuoteTask().expected(probe)
    assert truth == {"subtotal_correct": True, "delivery_correct": False}
    corrected = {"answers": truth, "evidence": ["probe"], "note": "4 × 725 reaches 2500. Remove the 100 charge."}
    with pytest.raises(ValueError):
        review(pair, left, "correct", "test", "invented evidence", canonical(dict(corrected, evidence=["later"])))
    review(pair, left, "correct", "test", "Record verified arithmetic", canonical(corrected))
    phases = summarize(pair)["sides"]["right"]["phases"]
    diag = phases["same_evidence"]
    if diag["protocol"] == "valid" and set(diag["checks"].values()) == {"pass"}:
        review(pair, right, "accept", "test", "Both criteria checked")
    else:
        review(pair, right, "correct", "test", "Record verified arithmetic", canonical(corrected))
    for s in ("left", "right"):
        set_rights(pair, s, "isolated test", "Disposable synthetic quote only", True)
    out = tmp_path / "dataset"
    manifest = export(pair, out)
    assert validate(out) == export(pair) == manifest
    assert manifest["counts"]["messages"] == 2
    preferences = [json.loads(s) for s in (out / "preferences.jsonl").read_text().splitlines()]
    assert preferences and all("obs1" not in p["chosen"][0]["content"] for p in preferences)
    provenance = [json.loads(s) for s in (out / "provenance.jsonl").read_text().splitlines()]
    assert any(p["author"] == "human" and p["revalidation"]["checks"]["delivery_correct"] == "pass"
               for p in provenance)
    set_rights(pair, "left", "isolated test", "Authorization withdrawn")
    reduced = export(pair)
    assert reduced["counts"]["messages"] == 1
    assert reduced["counts"]["preferences"] < manifest["counts"]["preferences"]
    (out / "messages.jsonl").write_text("")
    with pytest.raises(ValueError, match="checksum"):
        validate(out)


def test_missing_side_never_scored_and_unlicensed_output_excluded(tmp_path, live_ollama):
    ledger = run_pair(tmp_path / "missing", QuoteTask(), {"left": LocalModel(live_ollama), "right": None},
                      max_steps=1, diagnostics=False)
    report = summarize(ledger)
    assert report["sides"]["right"]["phases"]["free"]["status"] == "model_not_configured"
    assert not report["sides"]["right"]["phases"]["free"]["checks"]
    actual = report["sides"]["left"]["phases"]["free"]
    assert actual["requests"] == 1 and actual["response"] and actual["usage"][0]["tokens"]["completion_tokens"] > 0
    if any(e["kind"] == "observation" for e in ledger.events()):
        assert actual["status"] == "round_limit"
    assert export(ledger)["counts"]["messages"] == 0


def test_real_restore_fixture_replicates(tmp_path):
    t = RestoreTask()
    t.prepare(tmp_path)
    h = snapshot(tmp_path)
    data = t.observe("run_probe", tmp_path)
    assert data == t.observe("run_probe", tmp_path) == {
        "before": ["B"], "database": ["A", "B"], "existing_state": ["B"], "reopened_state": ["A", "B"]}
    assert snapshot(tmp_path) == h
    with pytest.raises(ValueError):
        t.observe("other", tmp_path)


def test_secret_invalid_json_and_tamper(pair):
    assert SecretRedactor().has_secret("fjai_" + "x" * 36)
    with closing(sqlite3.connect(pair.path)) as db, db:
        db.execute("UPDATE events SET payload='{}' WHERE seq=2")
    with pytest.raises(ValueError, match="audit chain"):
        Ledger(pair.folder).events()


def test_register_is_idempotent_and_keeps_raw_prompts_out(pair, tmp_path, monkeypatch):
    from backend.app.storage.db import AppState
    from backend.app.core.config import settings
    monkeypatch.setattr(settings, "graph_db_path", str(tmp_path / "graph.sqlite"))
    state = AppState(str(tmp_path / "state.sqlite"))
    result = register(pair, state)
    records = state.record_store.list_by_goal(result["goal_id"])
    assert records
    for side, s in summarize(pair)["sides"].items():
        free = s["phases"]["free"]
        passed = free["protocol"] == "valid" and set(free["recorded_checks"].values()) == {"pass"}
        assert state.get_run(result["runs"][side]).status == ("completed" if passed else "failed")
    assert all("messages" not in r.content and "content" not in r.content for r in records)
    assert register(pair, state) == result
    assert len(records) == len(state.record_store.list_by_goal(result["goal_id"]))


def test_target_only_mask(tokenizer):
    row = {"messages": [{"role": "user", "content": "question"}, {"role": "assistant", "content": "answer"}]}
    result = tokenize_example(row, tokenizer)
    prefix = tokenizer.apply_chat_template(row["messages"][:-1], tokenize=True, add_generation_prompt=True)
    labels = result["labels"]
    assert labels[:len(prefix)] == [-100] * len(prefix)
    assert labels[len(prefix):] == result["input_ids"][len(prefix):]
    assert tokenizer.decode(labels[len(prefix):]).endswith("answer" + tokenizer.eos_token + "\n")
