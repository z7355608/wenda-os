"""Exercise an explicitly started, loopback-only Wenda Phase 1 server."""
import argparse
import hashlib
import json
from pathlib import Path

import httpx

SAMPLE = Path(__file__).resolve().parents[1] / "samples/knowledge/wenda_os_phase6_sample.md"


def fetch(client, path, **kwargs):
    response = client.post("/api/" + path, **kwargs) if kwargs else client.get("/api/" + path)
    response.raise_for_status()
    return response.json()


def inspect_run(client, goal, success):
    gid = goal["goal_id"]
    run = fetch(client, f"goals/{gid}/runs", json={"max_iterations": 3})
    rid = run["run_id"]
    records = fetch(client, f"runs/{rid}/records")
    trace = fetch(client, f"runs/{rid}/trace")
    context = fetch(client, f"context/runs/{rid}")
    snapshot = fetch(client, f"world/runs/{rid}/snapshot")
    graph = fetch(client, f"evidence/runs/{rid}")
    entities = fetch(client, f"world/entities?run_id={rid}")
    relations = fetch(client, f"world/relations?run_id={rid}")
    cases = fetch(client, f"evals/cases?run_id={rid}")
    results = fetch(client, f"evals/runs/{rid}")
    assert trace == fetch(client, f"rag-debug/runs/{rid}")
    assert run["final_answer"] and run["final_answer"] == trace["final_answer"]
    meta = trace["metadata"]
    assert meta == context["trace_metadata"]
    assert rid == trace["run_id"] == graph["run_id"] == snapshot["run_id"] == context["run_id"]
    assert gid == snapshot["goal_id"] == context["goal_id"]
    assert meta["context_packet_id"] == context["context_packet_id"] == trace["context_packet_id"]
    assert meta["world_snapshot_id"] == context["world_snapshot_id"] == snapshot["snapshot_id"] == trace["world_snapshot_id"]
    assert meta["eval_case_id"] == trace["eval_case_id"] == cases[0]["eval_case_id"]
    assert len(cases) == 1 and cases[0]["target_id"] == rid
    assert len(results) == len(context["packets"]) == len(meta["attempts"]) == run["iteration"]
    assert set(snapshot["record_ids"]) == set(meta["related_record_ids"]) == {r["record_id"] for r in records}
    assert set(snapshot["entity_ids"]) == set(meta["related_entity_ids"]) == {e["entity_id"] for e in entities}
    assert set(snapshot["relation_ids"]) == set(meta["related_relation_ids"]) == {r["relation_id"] for r in relations}
    assert set(snapshot["evidence_ids"]) == {e["evidence_id"] for e in graph["evidence"]}
    assert set(snapshot["claim_ids"]) == {c["claim_id"] for c in graph["claims"]}
    assert all(r["immutable"] and r["run_id"] == rid for r in records)
    assert {r["record_type"] for r in records} >= {
        "goal", "retrieval", "context", "tool_invocation", "model_invocation", "verification", "decision",
    }
    ids = {item["entity_id"]: item["external_id"] for item in entities}
    edges = {(ids[r["source_entity_id"]], r["relation_type"], ids[r["target_entity_id"]]) for r in relations}
    assert (gid, "has_run", rid) in edges
    assert all((rid, "produces_record", r["record_id"]) in edges for r in records)
    by_id = {r["record_id"]: r for r in records}
    for packet, attempt, result in zip(context["packets"], meta["attempts"], results):
        assert packet["context_packet_id"] == result["context_packet_id"] == attempt["context_packet_id"]
        assert packet["world_snapshot_id"] == attempt["world_snapshot_id"]
        at_decision = fetch(client, f"world/runs/{rid}/snapshot?snapshot_id={packet['world_snapshot_id']}")
        assert attempt["decision_record_id"] in at_decision["record_ids"]
        assert result["eval_run_id"] == attempt["eval_run_id"]
        assert result["eval_case_id"] == cases[0]["eval_case_id"]
        vr = by_id[result["verification_record_id"]]
        assert vr["record_type"] == "verification" and vr["content"]["eval_result"] == result["result"]
        assert vr["content"]["eval_case_id"] == result["eval_case_id"]
        assert vr["content"]["eval_run_id"] == result["eval_run_id"]
        assert (result["eval_case_id"], "verifies", vr["record_id"]) in edges
        assert result["result"]["passed"] is success
        for src in packet["plan"]["sources"]:
            if src["source_type"] != "citation":
                assert (packet["context_packet_id"], "includes_context", src["ref_id"]) in edges
    for rec in records:
        if rec["record_type"] == "tool_invocation":
            tool = rec["content"]
            assert tool["caller"] == "loop_engine" and tool["tool_name"] == "search_knowledge"
            assert tool["status"] == "completed" and tool["input"]["retrieval_type"] == "keyword"
            assert (rid, "invokes_tool", tool["tool_invocation_id"]) in edges
    if success:
        assert run["status"] == "completed" and run["iteration"] == 1
        assert trace["final_context"] == context["final_context"] and trace["grounding_result"]["passed"]
        assert trace["citations"] and graph["evidence"] and 1 <= len(graph["claims"]) <= 3
        citations = {c["citation_id"]: c for c in trace["citations"]}
        evidence = {item["evidence_id"]: item for item in graph["evidence"]}
        for claim in graph["claims"]:
            assert claim["text"] in run["final_answer"] and claim["supported_by"]
            for eid in claim["supported_by"]:
                item = evidence[eid]
                citation = citations[item["metadata"]["citation_id"]]
                assert claim["text"] in " ".join(item["quote"].split())
                assert item["quote"] == citation["snippet"]
                assert (claim["claim_id"], "supported_by", eid) in edges
                assert (eid, "references_source", citation["chunk_id"]) in edges
                assert any((r["record_id"], "references_evidence", eid) in edges
                           for r in records if r["record_type"] == "evidence")
    else:
        assert run["status"] == "failed" and run["stop_condition"] == "grounding_failed"
        assert [a["decision"] for a in meta["attempts"]] == ["retry", "failed"]
        assert not trace["citations"] and not context["final_context"]
        assert len({p["world_snapshot_id"] for p in context["packets"]}) == 2
        assert {"failure_record", "decision_record", "eval_result"} <= {s["source_type"] for s in context["plan"]["sources"]}
        assert any(r["record_type"] == "failure" for r in records)
        assert all(e["evidence_type"] == "failure" for e in graph["evidence"])
    events = [e for e in fetch(client, "os/events") if e["target"] == rid]
    assert {"run.plan", "run.act", "run.verify", "run.decide", "trace.written"} <= {e["event_type"] for e in events}
    return dict(goal=goal, run=run, trace=trace, context_packets=context["packets"], snapshot=snapshot,
                evidence_graph=graph, eval_case=cases[0], eval_runs=results, records=records,
                entity_index=ids, relations=relations, events=events)


def run_demo(client):
    manifest = fetch(client, "os/manifest")
    if manifest.get("profile") != "phase1":
        raise RuntimeError("Start a separate WENDA_OS_PROFILE=phase1 server before writing demo data.")
    assert len(manifest["capabilities"]) == 11 and manifest["planned"]
    adapters = fetch(client, "compatibility/adapters")
    assert len(adapters) == 1 and adapters[0]["protocol"] == "mcp"
    assert adapters[0]["status"] == "placeholder" and not adapters[0]["can_execute"]
    assert {t["name"] for t in fetch(client, "tools")} == {"search_knowledge", "read_record", "read_document_chunk"}
    kb = fetch(client, "knowledge-bases", json={"name": "File upload demo"})
    kb_id = kb["knowledge_base_id"]
    payload = SAMPLE.read_bytes()
    doc = fetch(client, "documents/upload", data={"knowledge_base_id": kb_id},
                files={"file": (SAMPLE.name, payload, "text/markdown")})
    chunks = fetch(client, "documents/%s/chunks" % doc["document_id"])
    assert doc["status"] == "indexed" and chunks and all(c["document_id"] == doc["document_id"] for c in chunks)
    question = "根据文档摘录 local-first Agent OS 的 private knowledge 和 context packets 能力。"
    goal = fetch(client, "goals", json={"goal": question, "knowledge_base_ids": [kb_id]})
    success = inspect_run(client, goal, True)
    assert "local-first Agent OS" in success["run"]["final_answer"]
    texts = {c["chunk_id"]: c["text"] for c in chunks}
    hits = {h["chunk"]["chunk_id"]: h["chunk"]["text"] for h in success["trace"]["raw_retrieved_chunks"]}
    assert hits and all(texts[key] == text for key, text in hits.items())
    for citation in success["trace"]["citations"]:
        assert citation["document_id"] == doc["document_id"]
        assert citation["snippet"] in hits[citation["chunk_id"]]
        # TextChunker strips blank lines before indexing. Check each source line and every accepted claim.
        assert all(line in payload.decode() for line in citation["snippet"].splitlines())
    assert all(claim["text"] in payload.decode() for claim in success["evidence_graph"]["claims"])
    # Same uploaded document, deliberately absent keyword. Never accept a zero-score fallback.
    missing = fetch(client, "goals", json={"goal": "ZQX917_MISSING", "knowledge_base_ids": [kb_id]})
    failure = inspect_run(client, missing, False)
    assert not failure["trace"]["raw_retrieved_chunks"]
    assert success["eval_case"]["eval_case_id"] != failure["eval_case"]["eval_case_id"]
    return dict(manifest=manifest, adapters=adapters, kb=kb, document=doc, sha256=hashlib.sha256(payload).hexdigest(),
                chunks=chunks, success=success, failure=failure)


def main():
    if not __debug__:
        raise RuntimeError("Demo checks require Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="Save the inspected API results to a new JSON file")
    args = parser.parse_args()
    with httpx.Client(base_url="http://127.0.0.1:18080", trust_env=False, timeout=240) as client:
        health = fetch(client, "models/health-check", json={})
        if not health["ok"] or health["provider"] not in {"ollama", "compatible"}:
            raise RuntimeError(f"私有模型不可用，停止验收。{health}")
        receipt = run_demo(client)
        for case in ("success", "failure"):
            for record in receipt[case]["records"]:
                if record["record_type"] == "model_invocation":
                    call = record["content"]
                    assert call["provider"] == health["provider"] and call["model"] == health["details"]["model"]
                    assert call["status"] == "completed" and call["output_sha256"]
                    if call["provider"] == "ollama":
                        assert call["inference"]["done"] and call["usage"]["completion_tokens"] > 0
    if args.save:
        with args.save.open("x", encoding="utf-8") as output:
            json.dump(receipt, output, ensure_ascii=False, indent=2)
            output.write("\n")
    for key in ("success", "failure"):
        row = receipt[key]
        print(row["run"]["status"], row["run"]["run_id"], row["trace"]["trace_id"],
              row["snapshot"]["snapshot_id"], row["trace"]["context_packet_id"],
              row["eval_case"]["eval_case_id"], "evidence", len(row["evidence_graph"]["evidence"]),
              "eval_runs", len(row["eval_runs"]), "records", len(row["records"]))
        print(row["run"]["final_answer"])


if __name__ == "__main__":
    main()
