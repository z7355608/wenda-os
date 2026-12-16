"""Offline consistency check for recorded local experiments. Does not authenticate the host or repeat inference."""
import argparse
import json
from pathlib import Path

from backend.app.rag_doctor.calculation import PROMPT, compute, quantity, verify_calculation
from backend.app.schemas.rag import Citation
from tests.real_reasoning_acceptance import Strategy, compare, decide, plan, sha, stress_formula
from tests.real_stability_soak import summary


def check_answer(row, task, strategy, cap, locations):
    call, evaluation = row["model_call"], row["evaluation"]
    assert row["question"] == task["question"] and row["expected_value"] == task["expected_value"]
    assert row["strategy"] == strategy.version() and call["think"] == strategy.think
    assert row["budget"] == {"calls": 1, "num_predict": cap} and call.get("max_tokens", cap) == cap
    assert call["system_prompt"] == PROMPT + ("\n" + strategy.guidance if strategy.guidance else "")
    messages = [{"role": "system", "content": call["system_prompt"]},
                {"role": "user", "content": f"Goal: {task['question']}\n\nContext:\n{row['context']}"}]
    assert call["messages_sha256"] == sha(json.dumps(messages, ensure_ascii=False, separators=(",", ":")))
    assert evaluation["run_id"] == row["run_id"] and evaluation["result"]["reasons"] == row["reasons"]
    assert evaluation["context_packet_id"] == call["context_packet_id"] == row["context_packet_id"]
    assert all((evaluation["eval_case_id"], row["snapshot_id"], row["trace_id"]))
    passages = [line.split("] ", 1)[1] for line in row["context"].split("\n\n")]
    assert sorted(passages) == sorted(task["texts"])
    assert row["context"] == "\n\n".join(f"[{n}] {t}" for n, t in enumerate(passages, 1))
    evidence = {e["quote"]: e for e in row["evidence"] if e["source_chunk_id"]}
    assert sorted(evidence) == sorted(passages)
    if locations:
        by_text = {task["texts"][v["position"]]: d for d, v in locations.items()}
        assert all(locations[by_text[t]]["sha256"] == sha(t) and
                   locations[by_text[t]]["chunk"] == evidence[t]["source_chunk_id"] for t in passages)
        expected = sorted(by_text[t] for t in task["texts"][:4]) if task["rule"] else []
        assert row["expected_documents"] == expected
    if call["inference"]["done_reason"] == "length":
        assert row["stop"] == "output_budget_exhausted" and call["inference"]["eval_count"] == cap
        assert call["status"] == "failed" and "output" not in call and not row["claims"]
        assert not row["correct"] and not evaluation["result"]["passed"]
        return
    assert call["status"] == "completed" and call["output_sha256"] == sha(call["output"])
    if not locations:  # Earlier discovery receipts have no separate document-position table.
        proof = row["proof"]
        assert not evaluation["result"]["passed"] and not row["correct"] and not row["claims"]
        assert json.loads(call["output"]) == {k: proof[k] for k in ("formula", "answer")}
        value, refs = compute(proof["formula"], {n: quantity(t) for n, t in enumerate(passages, 1)})
        assert value == proof["recomputed"] and refs == proof["references"]
        assert value != proof["answer"] or value != task["expected_value"]
        return
    citations = [Citation(chunk_id=evidence[t]["source_chunk_id"], document_id=by_text[t],
                          title="source", snippet=t) for t in passages]
    proof, _, verdict = verify_calculation(call["output"], citations, {
        "expected_value": task["expected_value"], "expected_document_ids": expected})
    assert row["proof"] == proof and verdict.passed == evaluation["result"]["passed"]
    assert verdict.passed == bool(row["claims"])
    if verdict.passed:
        claim, = row["claims"]
        assert claim["run_id"] == row["run_id"] and claim["text"] == row["answer"].splitlines()[0]
        assert set(claim["supported_by"]) == {evidence[passages[i-1]]["evidence_id"] for i in proof["references"]}
        hits = stress_formula(dict(task, locations=locations), proof, {"citations": [c.model_dump() for c in citations]})
        assert row["counterfactuals_passed_of_32"] == hits and row["correct"] == (hits == 32)
    else:
        assert row["correct"] == (not task["rule"] and "insufficient_evidence" in verdict.reasons)


def check_experiment(source, diagnostic):
    raw = source.read_bytes()
    r, tasks = json.loads(raw), plan()
    assert r["status"] == "finished" and r["partitions"] == tasks
    assert r["suite_sha256"] == sha(json.dumps(tasks, ensure_ascii=False, sort_keys=True))
    proposal = r["proposal"]
    arms = {k: Strategy.model_validate(r[k]) for k in ("baseline", "candidate")}
    assert len(tasks["discovery"]) == len(r["discovery"])
    rows = list(r["discovery"])
    for row, task in zip(rows, tasks["discovery"]):
        check_answer(row, task, arms["baseline"], 1200, row.get("locations"))
    if r["decision"] == "no_candidate":
        assert proposal["decision"] != "candidate" and arms["baseline"].version() == r["selected_version"]
        assert not diagnostic and not r["gate"] and not r["confirmation"]
        print("no_candidate", proposal["decision"])
        return
    assert json.loads(proposal["output"]) == r["candidate"]
    assert json.loads(proposal["input"][1]["content"]) == {
        "parent": r["baseline"], "discovery_failures": [
            dict(question=d["question"], context=d["context"], answer=d["model_call"]["output"], errors=d["reasons"])
            for d in r["discovery"] if not d["correct"]]}
    groups = [("gate", r["gate"], 1200, r["gate_summary"]),
              ("confirmation", r["confirmation"], 1200, r["confirmation_summary"])]
    if diagnostic:
        d = json.loads(diagnostic.read_bytes())
        assert d["status"] == "finished" and d["source_sha256"] == sha(raw)
        assert d["diagnostic_only"] and d["original_decision"] == r["decision"]
        assert d["digest"] == r["digest"] and d["max_tokens"] == 2400
        groups.append(("confirmation", d["results"], 2400, d["summary"]))
    for split, pairs, cap, scores in groups:
        assert [p["case"] for p in pairs] == [task["case"] for task in tasks[split]]
        for pair, task, previous in zip(pairs, tasks[split], r[split]):
            for key, strategy in arms.items():
                row = pair[key]
                check_answer(row, task, strategy, cap, pair["locations"])
                assert row["model_call"]["messages_sha256"] == previous[key]["model_call"]["messages_sha256"]
                rows.append(row)
        assert compare(pairs) == scores
        tokens = {k: sum(p[k]["model_call"]["inference"]["eval_count"] for p in pairs) for k in arms}
        print(split, cap, scores, "tokens", tokens)
    assert all(row["model_digest"] == r["digest"] and row["model_call"]["provider"] == "ollama" for row in rows)
    calls = [row["model_call"] for row in rows] + [proposal]
    for call in calls:
        frame = call["inference"]
        assert frame["model"] == call["model"] == r["model"] and frame["done"]
        assert frame["total_duration"] >= frame["eval_duration"] > 0 and frame["eval_count"] > 0
        if frame["done_reason"] != "length":
            assert frame["done_reason"] == "stop" and frame["eval_count"] == call["usage"]["completion_tokens"]
            assert frame["prompt_eval_count"] == call["usage"]["prompt_tokens"] > 0
    assert len({c["inference"]["created_at"] for c in calls}) == len(calls)
    assert len({x["run_id"] for x in rows}) == len(rows)
    assert decide(r["gate_summary"], r["confirmation_summary"]) == r["decision"]
    selected = "candidate" if r["decision"] == "accepted_for_experiment" else "baseline"
    assert r["selected_version"] == arms[selected].version() and not r["weights_changed"] and not r["training"]
    print("inferences", len(calls), "decision", r["decision"])


def check_recovery(folder):
    soak = json.loads((folder / "REAL_STABILITY_SOAK.json").read_bytes())
    restore = json.loads((folder / "REAL_STABILITY_ACCEPTANCE.json").read_bytes())
    overlap = json.loads((folder / "REAL_CONCURRENT_INFERENCE.json").read_bytes())
    assert soak["model_digest"] == restore["model_digest"] == overlap["model_digest"]
    rows = overlap["runs"]
    assert overlap["status"] == "finished" and len(rows) == overlap["concurrent_clients"] == 4
    assert max(r["start_s"] for r in rows) < min(r["end_s"] for r in rows)
    assert len({r["goal"]["run_id"] for r in rows}) == len({r["days"] for r in rows}) == len(rows)
    assert len({r["goal"]["model_call"]["inference"]["created_at"] for r in rows}) == len(rows)
    for item in rows:
        goal = item["goal"]
        call = goal["model_call"]
        text = f"Orchid retention is {item['days']} days."
        assert goal["sha256"] == sha(text) and goal["proofs"][0]["quote"] == text
        assert call["output"] == "[1] " + text and call["output_sha256"] == sha(call["output"])
        assert call["inference"]["done_reason"] == "stop" and call["inference"]["eval_count"] > 0
        assert len(item["before"]) == 10 and item["before"] == item["recovered"]
    load = soak["load"]
    samples = [ms for items in load["latencies_ms"].values() for ms in items]
    assert summary(samples) == load["all_successful"] and len(samples) == load["requests"] and not load["errors"]
    assert len(soak["before"]) == 10 and soak["before"] == soak["before_signal"] == soak["recovered"]
    assert soak["acknowledged"] == soak["acknowledged_recovered"]
    assert soak["acknowledged"]["count"] == len(load["latencies_ms"]["write"])
    assert not soak["interrupt"]["acknowledged"] and not soak["interrupt"]["interrupted_goals_in_sqlite"]
    assert restore["before"] == restore["after_sigkill"] == restore["after_restore"]
    assert restore["acknowledged"] == restore["committed_after_sigkill"] == restore["committed_after_restore"]
    for db in (soak["after_signal_integrity"], restore["source_integrity"], restore["target_integrity"], overlap["integrity"]):
        assert db["state"] == db["graph"] == "ok" and not db["orphaned_edges"]
    print("read/write", load["all_successful"], "restart", soak["acknowledged"]["count"],
          "backup restore", restore["acknowledged"]["count"], "concurrent workflows", len(rows))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("验证需要启用 Python 断言")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("docs/REAL_REASONING_ACCEPTANCE.json"))
    parser.add_argument("--diagnostic", type=Path)
    parser.add_argument("--recovery", type=Path)
    args = parser.parse_args()
    check_experiment(args.source, args.diagnostic)
    if args.recovery:
        check_recovery(args.recovery)
