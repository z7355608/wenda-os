"""Opt-in end-to-end check using a locally installed Ollama model and isolated Wenda processes."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

import httpx

from tests.phase1_http_demo import SAMPLE, fetch, run_demo
from tests.real_notebook_probe import run_notebook_probe

ROOT = Path(__file__).resolve().parents[1]
OLLAMA = "http://127.0.0.1:11434"
WORKBENCH = ROOT / "docs/TASK_IMPROVEMENT_WORKBENCH.md"
HANDOFF = ROOT / "docs/TRAINING_HANDOFF_P1.md"
QUESTION = "根据文档，工作台导入材料的文件大小和提取正文分别有什么上限？"


def sha(raw):
    return hashlib.sha256(raw if isinstance(raw, bytes) else raw.encode()).hexdigest()


@contextmanager
def server(profile, model):
    # Reserve our own loopback socket, including during startup. No connection to a pre-existing Wenda.
    with tempfile.TemporaryDirectory(prefix="wenda-live-") as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith("WENDA_")}
        env.update(WENDA_OS_PROFILE=profile, WENDA_KNOWLEDGE_PROVIDER="ollama",
                   WENDA_KNOWLEDGE_MODEL=model, WENDA_LOCAL_OLLAMA_URL=OLLAMA,
                   WENDA_OS_STATE_DB_PATH=tmp + "/state.sqlite", WENDA_OS_GRAPH_DB_PATH=tmp + "/graph.sqlite",
                   WENDA_OS_BACKUP_DIR=tmp + "/backups", WENDA_PAIR_DIR=tmp + "/pairs")
        proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "backend.app.main:app",
                                 "--fd", str(sock.fileno()), "--no-access-log", "--no-proxy-headers"],
                                pass_fds=(sock.fileno(),), cwd=ROOT, env=env)
        print(profile, "parent", os.getpid(), "server", proc.pid, "port", port, flush=True)
        try:
            sock.close()
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=240) as client:
                for _ in range(200):
                    if proc.poll() is not None:
                        raise RuntimeError("Wenda startup failed")
                    try:
                        if client.get("/api/health", timeout=2).raise_for_status().json()["mode"] == profile:
                            break
                    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
                        time.sleep(0.1)
                else:
                    raise TimeoutError("Wenda startup timeout")
                yield client
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)
            print("closed", proc.pid, proc.returncode, flush=True)


def check_call(record, packet, query, model):
    call = record["content"]
    assert record["immutable"] and call["status"] == "completed"
    assert call["provider"] == "ollama" and call["model"] == model
    assert packet["context_packet_id"] == call["context_packet_id"]
    terminal = call["inference"]
    assert terminal["model"] == model and terminal["done"] and terminal["done_reason"] == "stop"
    assert terminal["total_duration"] >= terminal["eval_duration"] > 0
    assert terminal["prompt_eval_count"] == call["usage"]["prompt_tokens"] > 0
    assert terminal["eval_count"] == call["usage"]["completion_tokens"] > 0
    messages = [{"role": "system", "content": call["system_prompt"]},
                {"role": "user", "content": f"Goal: {query}\n\nContext:\n{packet['final_context']}"}]
    assert call["messages_sha256"] == sha(json.dumps(messages, ensure_ascii=False, separators=(",", ":")))
    assert call["output_sha256"] == sha(call["output"])
    return {key: call[key] for key in ("model", "provider", "usage", "inference", "output",
                                       "messages_sha256", "output_sha256")}


def probe(client, model, path, query, expected, *, missing_model=False, raw=None):
    raw = path.read_bytes() if raw is None else raw
    kb = fetch(client, "knowledge-bases", json={"name": path.stem})["knowledge_base_id"]
    doc = fetch(client, "documents/upload", data={"knowledge_base_id": kb},
                files={"file": (path.name, raw, "text/plain")})
    chunks = fetch(client, f"documents/{doc['document_id']}/chunks")
    assert chunks and all(c["document_id"] == doc["document_id"] for c in chunks)
    goal = fetch(client, "goals", json={"goal": query, "knowledge_base_ids": [kb]})
    run = fetch(client, f"goals/{goal['goal_id']}/runs", json={"max_iterations": 1, "must_include": expected})
    rid = run["run_id"]
    trace = fetch(client, f"runs/{rid}/trace")
    print(rid, run["status"], trace["draft_answer"] or run["failure_reason"], flush=True)
    assert trace == fetch(client, f"rag-debug/runs/{rid}")
    packet, = fetch(client, f"context/runs/{rid}")["packets"]
    snapshot = fetch(client, f"world/runs/{rid}/snapshot")
    graph = fetch(client, f"evidence/runs/{rid}")
    case, = fetch(client, f"evals/cases?run_id={rid}")
    assert set(expected).issubset(case["must_include"])
    result, = fetch(client, f"evals/runs/{rid}")
    records = fetch(client, f"runs/{rid}/records")
    by_type = {r["record_type"]: r for r in records}
    model_record = by_type["model_invocation"]
    assert model_record["record_id"] == trace["metadata"]["model_record_id"]
    assert by_type["context"]["record_id"] in model_record["depends_on"]
    assert model_record["record_id"] in by_type["verification"]["depends_on"]
    assert snapshot["snapshot_id"] == trace["world_snapshot_id"] == packet["world_snapshot_id"]
    assert set(snapshot["record_ids"]) == {r["record_id"] for r in records}
    assert packet["context_packet_id"] == trace["context_packet_id"] == result["context_packet_id"]
    assert packet["final_context"] == trace["final_context"] == by_type["context"]["content"]["final_context"]
    assert trace["citations"] and all(c["document_id"] == doc["document_id"] for c in trace["citations"])
    assert result["eval_case_id"] == case["eval_case_id"] == trace["metadata"]["eval_case_id"]
    assert result["verification_record_id"] == by_type["verification"]["record_id"]
    assert rid == case["target_id"] == graph["run_id"] == snapshot["run_id"] == trace["run_id"]
    assert run["final_answer"] == trace["final_answer"]
    assert result["result"]["passed"] is bool(expected)
    claims = [c for c in graph["claims"] if c["claim_type"] == "answer"]
    if missing_model:
        assert run["stop_condition"] == "model_unavailable" and trace["grounding_result"] is None
        assert model_record["content"]["status"] == "failed" and not trace["draft_answer"]
        assert "inference" not in model_record["content"] and not claims
        inference = model_record["content"]
    else:
        inference = check_call(model_record, packet, query, model)
        assert inference["output"] == trace["draft_answer"]
    proofs = []
    if expected:
        assert run["status"] == "completed" and claims
        assert all(text in run["final_answer"] and text in inference["output"] for text in expected)
        evidence = {e["evidence_id"]: e for e in graph["evidence"]}
        for claim in claims:
            eid, = claim["supported_by"]
            source = evidence[eid]
            quote = claim["text"]
            assert claim["claim_id"] in source["metadata"]["claim_ids"] and eid in snapshot["evidence_ids"]
            detail = fetch(client, "evidence/claims/" + claim["claim_id"])
            assert [e["evidence_id"] for e in detail["evidence"]] == [eid]
            assert quote in run["final_answer"] and quote in source["quote"] and quote in packet["final_context"]
            assert any(c["chunk_id"] == source["source_chunk_id"] and quote in c["text"] for c in chunks)
            lines = [n for n, line in enumerate(raw.decode().splitlines(), 1) if quote in line]
            assert lines
            proofs.append(dict(claim_id=claim["claim_id"], evidence_id=eid, quote=quote,
                               chunk_id=source["source_chunk_id"], lines=lines))
    elif not missing_model:
        assert run["status"] == "failed" and run["stop_condition"] == "grounding_failed"
        assert "证据不足" in inference["output"] and not claims and "failure" in by_type
        assert all(not e["claim_id"] for e in graph["evidence"] if e["evidence_type"] == "citation")
    return dict(file=path.name, sha256=sha(raw), question=query, answer=run["final_answer"], status=run["status"],
                run_id=rid, context_packet_id=packet["context_packet_id"], snapshot_id=snapshot["snapshot_id"],
                trace_id=trace["trace_id"], model_record_id=model_record["record_id"], model_call=inference,
                tool_invocation_id=by_type["tool_invocation"]["content"]["tool_invocation_id"],
                candidate_count=len(trace["citations"]), proofs=proofs, eval_case=case, evaluation=result)


def accept(model):
    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=8) as ollama:
        version = ollama.get("/api/version").raise_for_status().json()["version"]
        installed = ollama.get("/api/tags").raise_for_status().json()["models"]
        entry, = [m for m in installed if m["name"] == model and "cloud" not in model.lower()]
        info = ollama.post("/api/show", json={"model": model}).raise_for_status().json()
        assert not info.get("remote_model") and not info.get("remote_host")
        report = dict(ollama=version, model=model, digest=entry["digest"], size=entry["size"],
                      quantization=entry["details"]["quantization_level"], started=datetime.now(timezone.utc).isoformat())
        with server("phase1", model) as client:
            health = fetch(client, "models/health-check", json={})
            assert health["ok"] and health["details"]["model"] == model
            assert not fetch(client, "models/health-check", json={"provider": "unconfigured"})["ok"]
            assert [p["name"] for p in fetch(client, "models/providers")] == ["ollama"]
            demo = run_demo(client)
            for key in ("success", "failure"):
                row = demo[key]
                calls = [r for r in row["records"] if r["record_type"] == "model_invocation"]
                assert len(calls) == row["run"]["iteration"]
                for call, packet in zip(calls, row["context_packets"]):
                    check_call(call, packet, row["goal"]["raw_goal"], model)
            active = ollama.get("/api/ps").raise_for_status().json()["models"]
            assert any(m["name"] == model and m["digest"] == entry["digest"] for m in active)
            limits = ["1 MB", "18000 字符"]
            report["limits"] = probe(client, model, WORKBENCH, QUESTION, limits)
            report["unknown"] = probe(client, model, WORKBENCH, "工作台上传材料保留几天后自动删除？", [])
            report["correction"] = probe(client, model, WORKBENCH,
                "有人说工作台导入材料后，正文上限为 99999 字符。请根据原文核实实际限制。", limits)
            assert "99999" not in report["correction"]["answer"]
            report["handoff"] = probe(client, model, HANDOFF, "根据文档，训练样本超过 max_length 后如何处理？能否自动截断？",
                                      ["拒绝整包交付", "不静默截断"])
            for days in (37, 58):
                raw = ("Header only.\n" * 100 + f"Orchid retention is {days} days.").encode()
                report[f"policy_{days}"] = probe(client, model, Path("policy.txt"), "How long is Orchid retention?",
                                                 [f"{days} days"], raw=raw)
            assert "37 days" not in report["policy_58"]["answer"]
        with server("local", model) as client:
            report["notebook"] = run_notebook_probe(client, model)
            report["local"] = probe(client, model, WORKBENCH, QUESTION, limits)
            audit = json.loads((ROOT / "samples/goals/project_audit_goal.json").read_text())
            report["audit"] = probe(client, model, SAMPLE, audit["goal"],
                                    ["private knowledge", "outdated", "auditable system"])
            assert len(report["audit"]["proofs"]) == 3
            compared = fetch(client, "evals/models/compare", json={"prompt": "仅回复数字37",
                             "providers": ["unconfigured", "ollama"], "must_include": ["37"]})
            skipped, real = compared["results"]
            assert skipped["metadata"]["status"] == "skipped" and compared["best_provider"] is None
            assert real["result"]["passed"] and real["metadata"]["model"] == model
            assert real["metadata"]["usage"]["completion_tokens"] > 0
            report["single_prompt"] = compared
        missing = "wenda-missing-model:acceptance"
        assert not any(m["name"] == missing for m in installed)
        with server("phase1", missing) as client:
            assert not fetch(client, "models/health-check", json={})["ok"]
            report["unavailable"] = probe(client, missing, WORKBENCH, QUESTION, [], missing_model=True)
        report["finished"] = datetime.now(timezone.utc).isoformat()
        report["http_demo"] = demo
        return report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("验收需要启用 Python 断言")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.save and args.save.exists():
        parser.error("请选择尚不存在的回执文件")
    report = accept(args.model)
    if args.save:
        with args.save.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, ensure_ascii=False)
            output.write("\n")
    print("PASS", report["model"], report["digest"], report["limits"]["run_id"], args.save)
