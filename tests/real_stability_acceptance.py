"""Run a real model, load and recovery exercise on disposable loopback intranet instances."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import httpx

from tests.real_model_acceptance import OLLAMA, ROOT, SAMPLE, fetch, probe, sha

PROFILE = "intranet"


@contextmanager
def serve(folder, model, processes):
    """Use an exclusively reserved ephemeral port. Reuse only this exercise's databases."""
    folder.mkdir(exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith("WENDA_")}
        env.update(WENDA_OS_PROFILE=PROFILE, WENDA_KNOWLEDGE_PROVIDER="ollama", WENDA_KNOWLEDGE_MODEL=model,
                   WENDA_LOCAL_OLLAMA_URL=OLLAMA, WENDA_OS_STATE_DB_PATH=str(folder / "state.sqlite"),
                   WENDA_OS_GRAPH_DB_PATH=str(folder / "graph.sqlite"),
                   WENDA_OS_BACKUP_DIR=str(folder.parent / "backups"), WENDA_PAIR_DIR=str(folder / "pairs"))
        started = time.monotonic()
        proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "backend.app.main:app",
                                 "--fd", str(sock.fileno()), "--no-access-log", "--no-proxy-headers"],
                                pass_fds=(sock.fileno(),), cwd=ROOT, env=env)
        item = {"parent": os.getpid(), "pid": proc.pid, "port": port, "store": folder.name}
        processes.append(item)
        try:
            print("start", item, flush=True)
            sock.close()
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=240) as client:
                while time.monotonic() - started < 30:
                    if proc.poll() is not None:
                        raise RuntimeError("server exited during startup")
                    try:
                        assert fetch(client, "health/live")["profile"] == PROFILE
                        ready = fetch(client, "health/ready")
                        assert ready["status"] == "ready"
                        for db in ("state", "graph"):
                            assert Path(ready["checks"][db + "_db"]["path"]) == folder / (db + ".sqlite")
                        item["ready_ms"] = round(1000 * (time.monotonic() - started), 2)
                        break
                    except httpx.ConnectError:
                        time.sleep(0.1)
                else:
                    raise TimeoutError("server failed to report readiness")
                yield client, proc
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)
            item["exit"] = proc.returncode
            print("exit", proc.pid, proc.returncode, flush=True)


def run_goal(client, model):
    return probe(client, model, SAMPLE, "根据文档摘录 local-first Agent OS 的 private knowledge 和 context packets 能力。",
                 ["local-first Agent OS", "context packets"])


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def artifacts(client, result):
    run = result["run_id"]
    return {
        "run": fetch(client, f"runs/{run}"),
        "context_packet": fetch(client, f"context/packets/{result['context_packet_id']}"),
        "snapshot": fetch(client, f"world/runs/{run}/snapshot?snapshot_id={result['snapshot_id']}"),
        "evidence": fetch(client, f"evidence/runs/{run}"),
        "eval_case": fetch(client, f"evals/cases/{result['eval_case']['eval_case_id']}"),
        "eval_runs": fetch(client, f"evals/runs/{run}"),
        "trace": fetch(client, f"runs/{run}/trace"),
        "records": fetch(client, f"runs/{run}/records"),
        "entities": fetch(client, f"world/entities?run_id={run}"),
        "relations": fetch(client, f"world/relations?run_id={run}"),
    }


def verify_artifacts(client, goal, expected=None):
    data = artifacts(client, goal)
    rid = goal["run_id"]
    snapshot = data["snapshot"]
    assert data["trace"] == fetch(client, f"rag-debug/runs/{rid}")
    assert data["trace"]["trace_id"] == goal["trace_id"]
    assert data["trace"]["final_answer"] == goal["answer"] == data["run"]["final_answer"]
    assert data["trace"]["world_snapshot_id"] == goal["snapshot_id"] == snapshot["snapshot_id"]
    assert data["trace"]["context_packet_id"] == data["context_packet"]["context_packet_id"]
    assert data["eval_case"] == goal["eval_case"] and data["eval_runs"] == [goal["evaluation"]]
    assert {item["record_id"] for item in data["records"]} == set(snapshot["record_ids"])
    assert {item["entity_id"] for item in data["entities"]} == set(snapshot["entity_ids"])
    assert {item["relation_id"] for item in data["relations"]} == set(snapshot["relation_ids"])
    assert {item["claim_id"] for item in data["evidence"]["claims"]} == set(snapshot["claim_ids"])
    assert {item["evidence_id"] for item in data["evidence"]["evidence"]} == set(snapshot["evidence_ids"])
    for item in goal["proofs"]:
        evidence = fetch(client, "evidence/claims/" + item["claim_id"])
        assert item["evidence_id"] in snapshot["evidence_ids"]
        assert any(e["evidence_id"] == item["evidence_id"] and item["quote"] in e["quote"]
                   for e in evidence["evidence"])
    hashes = {name: digest(value) for name, value in data.items()}
    if expected is not None:
        assert expected == hashes, [key for key in hashes if hashes[key] != expected[key]]
    return hashes


def exercise(client, goal, hashes, concurrency=12, rounds=60):
    # Five real artifact reads per independent goal creation. No paid or synthetic inference on load.
    rid = goal["run_id"]
    paths = {
        "context_packet": f"context/packets/{goal['context_packet_id']}",
        "snapshot": f"world/runs/{rid}/snapshot",
        "trace": f"runs/{rid}/trace",
        "eval_case": f"evals/cases/{goal['eval_case']['eval_case_id']}",
        "evidence": f"evidence/runs/{rid}",
    }
    kb = goal["eval_case"]["input"]["knowledge_base_ids"]
    writes = {}
    jobs = [(name, i) for i in range(rounds) for name in ("create_goal", *paths)]

    def request(job):
        name, i = job
        start = time.perf_counter()
        if name == "create_goal":
            payload = {"goal": f"负载验证 {i}，查询文档中的私有知识处理方式", "knowledge_base_ids": kb}
            response = client.post("/api/goals", json=payload, timeout=15)
        else:
            response = client.get("/api/" + paths[name], timeout=15)
        elapsed = round((time.perf_counter() - start) * 1000, 3)
        obj = response.raise_for_status().json()
        if name == "create_goal":
            assert obj["raw_goal"] == payload["goal"] and obj["metadata"]["knowledge_base_ids"] == kb
            writes[obj["goal_id"]] = digest(obj)
        else:
            assert digest(obj) == hashes[name], name
        return name, response.status_code, elapsed

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(request, jobs))
    duration = time.perf_counter() - started
    assert len(writes) == rounds and all(code == 200 for _, code, _ in results)
    stats = {"workers": concurrency, "requests": len(results), "http_200": len(results),
             "elapsed_s": round(duration, 4), "requests_per_second": round(len(results) / duration, 2)}
    for group in ("reads", "writes", "all"):
        samples = sorted(ms for name, _, ms in results if group == "all" or (name == "create_goal") == (group == "writes"))
        stats[group] = {"count": len(samples), "ms": {f"p{p}": samples[math.ceil(len(samples) * p / 100) - 1]
                                                      for p in (50, 95, 99, 100)}}
    stats["latency_ms"] = {k: [ms for name, _, ms in results if name == k] for k in ("create_goal", *paths)}
    return stats, writes


def check_writes(client, writes):
    observed = {key: digest(fetch(client, f"goals/{key}")) for key in writes}
    assert writes == observed
    return {"count": len(observed), "sha256": digest(observed)}


def integrity(folder):
    result = {}
    for name in ("state", "graph"):
        with closing(sqlite3.connect((folder / (name + ".sqlite")).as_uri() + "?mode=ro", uri=True)) as db:
            checks = [r[0] for r in db.execute("PRAGMA integrity_check")]
            assert checks == ["ok"], checks
            result[name] = checks[0]
            if name == "graph":
                dangling = db.execute("""SELECT COUNT(*) FROM graph_edges e
                    LEFT JOIN graph_nodes src ON src.entity_id = e.source_entity_id
                    LEFT JOIN graph_nodes dst ON dst.entity_id = e.target_entity_id
                    WHERE src.entity_id IS NULL OR dst.entity_id IS NULL""").fetchone()[0]
                assert dangling == 0, dangling
                result["orphaned_edges"] = dangling
                result["rows"] = {table: db.execute("SELECT COUNT(*) FROM graph_" + table).fetchone()[0]
                                  for table in ("nodes", "edges", "claims", "evidence", "snapshots")}
    return result


def recover(base, model, history, goal, before, writes):
    source, target = base / "source", base / "restored"
    checks = {"source_integrity": integrity(source)}
    with serve(source, model, history) as (c, _):
        checks["after_sigkill"] = verify_artifacts(c, goal, before)
        checks["committed_after_sigkill"] = check_writes(c, writes)
        backup = fetch(c, "admin/backups", json={})
        checks["backup_id"] = backup["backup_id"]
        checks["backup_export_sha256"] = sha(Path(backup["export_path"]).read_bytes())
    assert integrity(source) == checks["source_integrity"]
    with serve(target, model, history) as (c, _):
        assert c.get("/api/runs/" + goal["run_id"]).status_code == 404
        restored = fetch(c, f"admin/backups/{backup['backup_id']}/restore", json={})
        assert restored["restored"] and not restored["errors"] and not restored["warnings"]
        assert restored["imported_state_objects"] == backup["state_object_count"]
        assert restored["imported_graph_rows"] == backup["graph_counts"]
        checks["restore"] = restored
    with serve(target, model, history) as (c, _):
        checks["after_restore"] = verify_artifacts(c, goal, before)
        checks["committed_after_restore"] = check_writes(c, writes)
    checks["target_integrity"] = integrity(target)
    return checks


def comparison(report):
    """Describe the measured recovery scope without treating a merge as an exact database clone."""
    assert report["before"] == report["after_sigkill"] == report["after_restore"]
    assert report["acknowledged"] == report["committed_after_sigkill"] == report["committed_after_restore"]
    original = report["source_integrity"]["rows"]
    recovered = report["target_integrity"]["rows"]
    return {
        "matching_api_payloads": sorted(report["before"]),
        "matching_acknowledged_goals": report["acknowledged"]["count"],
        "restored_minus_source_rows": {key: recovered[key] - original[key] for key in original},
        "restore_boundary": "Restore merges into an initialized installation. Its own bootstrap resources remain. "
                            "The scoped run payloads are compared by SHA-256, not the entire database.",
        "fault_boundary": "One SIGKILL after writes were acknowledged. No in-flight inference kill, power cut, "
                          "replication, network partition, sustained load, or live deployment was tested.",
    }


def accept(model):
    report = {"profile": PROFILE, "deployment": "one Uvicorn process on loopback, two SQLite databases",
              "scope": "SIGKILL after acknowledged commits only. Load covers reads and Goal creation, not model throughput.",
              "started": datetime.now(timezone.utc).isoformat(), "processes": []}
    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=8) as ollama:
        installed = ollama.get("/api/tags").raise_for_status().json()["models"]
        local, = [m for m in installed if m["name"] == model and "cloud" not in model.lower()]
        info = ollama.post("/api/show", json={"model": model}).raise_for_status().json()
        assert not info.get("remote_model") and not info.get("remote_host")
        report["model_digest"] = local["digest"]
    with tempfile.TemporaryDirectory(prefix="wenda-resilience-") as tmp:
        base = Path(tmp)
        with serve(base / "source", model, report["processes"]) as (c, p):
            goal = report["goal"] = run_goal(c, model)
            before = report["before"] = verify_artifacts(c, goal)
            report["load"], writes = exercise(c, goal, before)
            report["acknowledged"] = {"count": len(writes), "sha256": digest(writes)}
            assert fetch(c, "health/ready")["status"] == "ready" and p.poll() is None
            p.kill()  # The isolated child just created by this context, never an existing listener.
            assert p.wait(timeout=15) == -signal.SIGKILL
        report.update(recover(base, model, report["processes"], goal, before, writes))
    assert [p["exit"] for p in report["processes"]] == [-signal.SIGKILL, 0, 0, 0]
    report["comparison"] = comparison(report)
    report["finished"] = datetime.now(timezone.utc).isoformat()
    return report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.save and args.save.exists():
        parser.error("Choose a new receipt path")
    report = accept(args.model)
    if args.save:
        with args.save.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, ensure_ascii=False)
            output.write("\n")
    print("PASS", report["goal"]["run_id"], report["load"]["all"], report["load"]["requests_per_second"])
