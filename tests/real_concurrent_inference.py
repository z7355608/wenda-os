"""Four overlapping HTTP workflows, identical question and filename, different approved test material."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from threading import Barrier
from time import monotonic

import httpx

from tests.real_stability_acceptance import OLLAMA, PROFILE, integrity, probe, serve, verify_artifacts


def run(model, output):
    if not __debug__ or output.exists():
        raise RuntimeError("需要 Python 断言和新的回执路径")
    days = (37, 58, 42, 91)
    report = dict(status="incomplete", profile=PROFILE, model=model, processes=[], runs=[],
                  started=datetime.now(timezone.utc).isoformat(), concurrent_clients=len(days),
                  scope="Concurrent API clients. Ollama may queue model inference internally.")

    def save():
        tmp = output.with_suffix(".partial")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(output)

    with tempfile.TemporaryDirectory(prefix="wenda-overlap-") as tmp, httpx.Client(
            base_url=OLLAMA, trust_env=False, timeout=12) as endpoint:
        tags = endpoint.get("/api/tags").raise_for_status().json()["models"]
        tag, = [m for m in tags if m["name"] == model and "cloud" not in model.lower()]
        report["model_digest"] = tag["digest"]
        folder = Path(tmp) / "instance"
        try:
            with serve(folder, model, report["processes"]) as (client, _):
                together = Barrier(len(days), timeout=20)
                origin = monotonic()

                def workflow(value):
                    together.wait()
                    start = monotonic() - origin
                    material = f"Orchid retention is {value} days."
                    result = probe(client, model, Path("policy.txt"), "How long is Orchid retention?",
                                   [material], raw=material.encode())
                    assert result["candidate_count"] == 1 and result["model_call"]["output"].strip() == "[1] " + material
                    assert len(result["proofs"]) == 1 and result["proofs"][0]["quote"] == material
                    return dict(days=value, start_s=round(start, 4), end_s=round(monotonic() - origin, 4), goal=result)

                with ThreadPoolExecutor(max_workers=len(days)) as pool:
                    for row in pool.map(workflow, days):
                        report["runs"].append(row)
                        save()
                rows = report["runs"]
                assert max(r["start_s"] for r in rows) < min(r["end_s"] for r in rows)
                for key in ("run_id", "context_packet_id", "snapshot_id", "trace_id", "model_record_id", "sha256"):
                    assert len({r["goal"][key] for r in rows}) == len(days)
                assert len({r["goal"]["eval_case"]["eval_case_id"] for r in rows}) == len(days)
                assert len({r["goal"]["proofs"][0]["evidence_id"] for r in rows}) == len(days)
                assert len({r["goal"]["model_call"]["inference"]["created_at"] for r in rows}) == len(days)
                for row in rows:
                    row["before"] = verify_artifacts(client, row["goal"])
                active = endpoint.get("/api/ps").raise_for_status().json()["models"]
                assert any(m["name"] == model and m["digest"] == tag["digest"] for m in active)
            with serve(folder, model, report["processes"]) as (client, _):
                for row in rows:
                    row["recovered"] = verify_artifacts(client, row["goal"], row["before"])
            report.update(integrity=integrity(folder), status="finished", finished=datetime.now(timezone.utc).isoformat())
        finally:
            save()
    print(report["status"], [(r["days"], r["end_s"]) for r in report["runs"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--save", required=True, type=Path)
    args = parser.parse_args()
    run(args.model, args.save)
