"""Reproduce synthetic cases on loopback. Never use the everyday databases."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import sys
import time
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.real_model_acceptance import OLLAMA, server


def fingerprint(data):
    return hashlib.sha256(data.encode()).hexdigest()


def check_case(c, case, model, *, archive=None):
    def post(url, **options):
        return c.post("/api/" + url, **options).raise_for_status().json()

    book = post("notebooks", json={"title": case["id"]})["id"]
    docs = []
    for doc in case["documents"]:
        text = "\n".join(doc["lines"])
        item = post(f"notebooks/{book}/documents", files={"file": (doc["name"], text.encode())},
                    data={"version": doc["version"]})
        assert item["sha256"] == fingerprint(text)
        docs.append(item["id"])
    # Only source material, question and fresh identifiers cross the API.
    body = dict(book_id=book, documents=docs, question=case["question"], request_id=uuid.uuid4().hex)
    result = post("verifications", json=body)
    stop = time.monotonic() + 320
    while result["status"] in ("queued", "running"):
        if time.monotonic() > stop:
            raise TimeoutError(case["id"])
        time.sleep(.25)
        result = c.get("/api/verifications/" + result["run_id"]).raise_for_status().json()
    if archive:
        (archive / (case["id"] + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        outputs = []
        for call in result["details"]["calls"]:
            record = c.get("/api/records/" + call["record_id"]).raise_for_status().json()
            assert record["run_id"] == result["run_id"]
            data = record["content"]
            receipt = data.get("review", {}).get("receipt", data)
            text = receipt.get("output")
            if text is not None:
                assert fingerprint(text) == call["output_sha256"]
            outputs.append({"purpose": call["purpose"], "record_id": call["record_id"],
                            "output": text, "check": receipt.get("conflict_check")})
        folder = archive / "model-outputs"
        folder.mkdir(exist_ok=True)
        (folder / (case["id"] + ".json")).write_text(
            json.dumps(outputs, ensure_ascii=False, indent=2), encoding="utf-8")
    assert [v["id"] for v in result["documents"]] == docs
    return assess(case, result, model)


def assess(case, result, model):
    """Score the observable outcome. Neither expected references nor reasons are model inputs."""
    print(case["id"], result["status"], result["reason"], result["call_count"],
          [v["ref"] for v in result["citations"]], flush=True)
    assert result["model"] == model and result["provider"] == "ollama"
    assert result["question"] == case["question"] and result["call_count"] > 0
    docs = [v["id"] for v in result["documents"]]
    assert len(docs) == len(case["documents"]) == len(set(docs))
    for doc, expected in zip(result["documents"], case["documents"]):
        assert doc["name"] == expected["name"] and doc["version"] == expected["version"]
        assert doc["sha256"] == fingerprint("\n".join(expected["lines"]))
    assert len(result["details"]["calls"]) == result["call_count"]
    calls = []
    for call in result["details"]["calls"]:
        frame = call["inference"]
        assert frame["done"] and frame["model"] == model and frame["done_reason"] == "stop"
        assert frame["eval_count"] > 0 and frame["prompt_eval_count"] > 0
        calls.append({k: frame[k] for k in ("created_at", "prompt_eval_count", "eval_count", "done_reason")})
    for citation in result["citations"]:
        i = docs.index(citation["document_id"])
        assert 1 <= citation["line"] <= len(case["documents"][i]["lines"])
        assert citation["sha256"] == result["documents"][i]["sha256"]
        assert citation["ref"] == f'D{i+1}:L{citation["line"]}'
        assert citation["quote"] == case["documents"][i]["lines"][citation["line"] - 1]
    actual = sorted(row["ref"] for row in result["citations"])
    assert (result["reason"], actual) == (case["reason"], sorted(case["refs"])), case["id"]
    if result["reason"] == "supported":
        assert result["status"] == "completed" and actual
        assert sorted(result["answer"].splitlines()) == sorted(c["quote"] for c in result["citations"])
    else:
        assert result["status"] == "insufficient" and not result["answer"]
    assert result["details"]["eval_case_id"] and result["details"]["context_packet_id"]
    return {**case, "answer": result["answer"], "calls": calls, "duration_ms": result["duration_ms"],
            "events": [{"phase": e["phase"], "label": e["label"]} for e in result["progress"]["events"]],
            "run_id": result["run_id"],
            "hashes": [d["sha256"] for d in result["documents"]]}


def main():
    if not __debug__:
        raise SystemExit("Python assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("showcase", "challenge", "followup"), default="showcase")
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--output", type=Path, required=True, help="new local result directory")
    args = parser.parse_args()
    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=10) as client:
        tags = client.get("/api/tags").raise_for_status().json()["models"]
        model = next((v for v in tags if v["name"] == args.model and not v.get("remote_model")
                      and not v.get("remote_host") and "cloud" not in v["name"].lower()), None)
        if not model:
            raise SystemExit("请先准备好指定的本机模型")
    args.output.mkdir(parents=True, exist_ok=False)
    path = ROOT / "samples" / args.suite / "cases.json"
    cases = json.loads(path.read_text(encoding="utf-8"))
    if not cases or not all(re.fullmatch("[a-zA-Z0-9_-]{1,48}", t["id"]) for t in cases) or len(
            set(t["id"] for t in cases)) != len(cases):
        raise ValueError("invalid or duplicate case id")
    files = [p for p in (ROOT / "backend/app").rglob("*.py") if "__pycache__" not in p.parts]
    files.append(Path(__file__).resolve())
    code = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
    summary = {"code_sha256": fingerprint(json.dumps(code, sort_keys=True)),
               "suite": args.suite, "model": args.model, "digest": model["digest"],
               "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
               "total": len(cases), "passed": 0, "rows": []}
    results = []
    with server("local", args.model) as client:
        for case in cases:
            verdict = "passed"
            record = args.output / (case["id"] + ".json")
            try:
                results.append(check_case(client, case, args.model, archive=args.output))
                summary["passed"] += 1
            except (AssertionError, KeyError, ValueError, IndexError):
                verdict = "mismatch" if record.exists() else "incomplete"
            except (httpx.HTTPError, TimeoutError):
                verdict = "unavailable"
            raw = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
            if raw and raw.get("status") not in ("completed", "insufficient"):
                verdict = "incomplete"
            summary["rows"].append(dict(id=case["id"], score=verdict, expected=case["reason"],
                reason=raw.get("reason"), refs=[ref.get("ref") for ref in raw.get("citations", [])],
                calls=raw.get("call_count"), duration_ms=raw.get("duration_ms")))
            (args.output / "summary.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{summary['passed']} / {summary['total']} · {args.output / 'summary.json'}")
    if summary["passed"] != summary["total"]:
        raise SystemExit(1)
    data = {"model": args.model, "digest": model["digest"], "cases": results}
    (args.output / "replay.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
