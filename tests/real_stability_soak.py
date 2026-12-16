"""Loopback sustained read/write test and a separate, deliberately interrupted HTTP write."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import signal
import sqlite3
import tempfile
from threading import Event
import time

import httpx

from tests.real_stability_acceptance import (
    OLLAMA, PROFILE, check_writes, digest, fetch, integrity, run_goal, serve, verify_artifacts,
)


def summary(milliseconds):
    samples = sorted(milliseconds)
    return dict(count=len(samples), **{f"p{p}_ms": samples[math.ceil(len(samples) * p / 100) - 1]
                                     for p in (50, 95, 99, 100)})


def sustained(client, goal, hashes, seconds):
    rid = goal["run_id"]
    urls = {
        "context_packet": f"context/packets/{goal['context_packet_id']}",
        "snapshot": f"world/runs/{rid}/snapshot",
        "trace": f"runs/{rid}/trace",
        "eval_case": f"evals/cases/{goal['eval_case']['eval_case_id']}",
        "evidence": f"evidence/runs/{rid}",
    }
    kb = goal["eval_case"]["input"]["knowledge_base_ids"]
    writes, errors, windows = {}, [], []
    samples = {k: [] for k in ("write", *urls)}
    names = list(samples) * 2

    def task(name, sequence):
        start = time.monotonic()
        try:
            if name == "write":
                question = f"任务 {sequence} 请根据文档查证项目的本地知识能力。"
                result = client.post("/api/goals", json={"goal": question, "knowledge_base_ids": kb}, timeout=10)
            else:
                result = client.get("/api/" + urls[name], timeout=10)
            latency = round((time.monotonic() - start) * 1000, 3)
            assert result.status_code == 200, result.status_code
            value = result.json()
            if name == "write":
                assert value["raw_goal"] == question and value["metadata"]["knowledge_base_ids"] == kb
                return latency, (value["goal_id"], digest(value)), None
            assert digest(value) == hashes[name], "content mismatch"
            return latency, None, None
        except Exception as exc:
            return None, None, {"sequence": sequence, "route": name, "error": type(exc).__name__}

    interval = 0.5
    batches = seconds * 2
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        for batch in range(batches):
            window = batch // 20
            if window == len(windows):
                windows.append({"offset_s": round(time.monotonic() - started, 3), "ok": 0, "errors": 0, "latencies": []})
            futures = [pool.submit(task, name, batch * len(names) + n) for n, name in enumerate(names)]
            for name, future in zip(names, futures):
                elapsed, write, error = future.result()
                if error:
                    errors.append(error)
                    windows[window]["errors"] += 1
                    continue
                if write:
                    assert write[0] not in writes
                    writes[write[0]] = write[1]
                samples[name].append(elapsed)
                windows[window]["latencies"].append(elapsed)
                windows[window]["ok"] += 1
            if (batch + 1) % 20 == 0:
                print("10-second interval", window + 1, windows[window]["ok"], "ok", windows[window]["errors"], "errors", flush=True)
            time.sleep(max(0, started + (batch + 1) * interval - time.monotonic()))
    elapsed = time.monotonic() - started
    for window in windows:
        latencies = window.pop("latencies")
        if latencies:
            window.update(summary(latencies))
    reads = [x for k in urls for x in samples[k]]
    count = len(names) * batches
    assert elapsed >= seconds and count == len(reads) + len(writes) + len(errors)
    return {"elapsed_s": round(elapsed, 4), "interval_s": interval, "batch_width": len(names), "batches": batches,
            "requests": count, "rps": round(count / elapsed, 3), "errors": len(errors), "first_errors": errors[:10],
            "error_rate": len(errors) / count, "successful_reads": summary(reads),
            "successful_writes": summary(samples["write"]), "all_successful": summary(reads + samples["write"]),
            "windows": windows, "latencies_ms": samples}, writes


def interrupt_write(client, process, folder):
    """Block the lone writer before commit, wait for a sent request, kill only our own child."""
    marker = "验收未确认写入，不应出现在已提交目标中。"
    sent = Event()

    def trace(name, info):
        if name.endswith("send_request_body.complete"):
            sent.set()

    with closing(sqlite3.connect(folder / "state.sqlite")) as db, ThreadPoolExecutor(max_workers=1) as pool:
        db.execute("BEGIN IMMEDIATE")
        try:
            future = pool.submit(client.post, "/api/goals", json={"goal": marker}, timeout=10, extensions={"trace": trace})
            assert sent.wait(timeout=2)
            time.sleep(0.25)
            assert process.poll() is None and not future.done()
            process.kill()
            assert process.wait(timeout=10) == -signal.SIGKILL
            try:
                future.result(timeout=10)
            except httpx.TransportError as exc:
                failure = type(exc).__name__
            else:
                raise AssertionError("expected an interrupted HTTP connection")
        finally:
            db.rollback()
    return {"marker": marker, "fault": "SIGKILL with a client request body sent, no reply, SQLite write lock held",
            "acknowledged": False, "transport_error": failure}


def accept(model, seconds):
    report = {"profile": PROFILE, "started": datetime.now(timezone.utc).isoformat(), "processes": [],
              "scope": "One local intranet instance. Real model used only to seed the measured run. The timed phase "
                       "checks five API artifacts and creates goals without running inference. The deliberately "
                       "interrupted request is outside the timed phase. No inference throughput, SLA or power failure claim."}
    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=8) as ollama:
        entry, = [m for m in ollama.get("/api/tags").raise_for_status().json()["models"]
                  if m["name"] == model and "cloud" not in model.lower()]
        info = ollama.post("/api/show", json={"model": model}).raise_for_status().json()
        assert not info.get("remote_model") and not info.get("remote_host")
        report["model_digest"] = entry["digest"]
    with tempfile.TemporaryDirectory(prefix="wenda-soak-") as tmp:
        folder = Path(tmp) / "source"
        with serve(folder, model, report["processes"]) as (client, proc):
            goal = report["goal"] = run_goal(client, model)
            before = report["before"] = verify_artifacts(client, goal)
            load, writes = sustained(client, goal, before, seconds)
            report["load"] = load
            report["acknowledged"] = {"count": len(writes), "sha256": digest(writes)}
            assert fetch(client, "health/ready")["status"] == "ready"
            report["before_signal"] = verify_artifacts(client, goal, before)
            report["interrupt"] = interrupt_write(client, proc, folder)
        report["after_signal_integrity"] = integrity(folder)
        with serve(folder, model, report["processes"]) as (client, _):
            report["recovered"] = verify_artifacts(client, goal, before)
            report["acknowledged_recovered"] = check_writes(client, writes)
        assert report["after_signal_integrity"] == integrity(folder)
        with closing(sqlite3.connect((folder / "state.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            count, interrupted = db.execute(
                "SELECT COUNT(*), SUM(instr(payload,?)>0) FROM state_objects WHERE kind='goal'",
                (report["interrupt"]["marker"],)).fetchone()
            report["interrupt"].update(goals_in_sqlite=count, interrupted_goals_in_sqlite=interrupted)
            assert count == 1 + len(writes) and interrupted == 0
    report["finished"] = datetime.now(timezone.utc).isoformat()
    return report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--save", type=Path, required=True)
    args = parser.parse_args()
    if not 120 <= args.seconds <= 600 or args.save.exists():
        parser.error("Use a duration between 120 and 600 seconds and a new receipt path")
    report = accept(args.model, args.seconds)
    args.save.open("x", encoding="utf-8").write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print("finished", report["goal"]["run_id"], report["load"]["all_successful"], report["interrupt"])
    assert report["load"]["errors"] == 0
