"""Repeat the complete confirmation split at a larger, equal cap. Never alter the policy decision."""
import argparse
import json
from pathlib import Path

import httpx

from tests.real_reasoning_acceptance import OLLAMA, Strategy, compare, freeze, now, plan, server, sha, solve

LIMIT = 2400


def main(source, output):
    if not __debug__ or output.exists():
        raise RuntimeError("需要 Python 断言和新的回执路径")
    raw = source.read_bytes()
    original = json.loads(raw)
    suite = plan()
    assert original["status"] == "finished" and original["partitions"] == suite
    assert original["suite_sha256"] == sha(json.dumps(suite, ensure_ascii=False, sort_keys=True))
    assert original["confirmation_summary"] == compare(original["confirmation"])
    assert [r["case"] for r in original["confirmation"]] == [t["case"] for t in suite["confirmation"]]
    model, digest = original["model"], original["digest"]
    strategies = {k: Strategy.model_validate(original[k]) for k in ("baseline", "candidate")}
    report = dict(started=now(), status="incomplete", model=model, digest=digest,
                  source_sha256=sha(raw), suite_sha256=original["suite_sha256"], max_tokens=LIMIT,
                  diagnostic_only=True, original_decision=original["decision"], results=[])

    def save():
        tmp = output.with_suffix(".partial")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(output)

    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=12) as endpoint:
        def verify_model():
            tags = endpoint.get("/api/tags").raise_for_status().json()["models"]
            tag, = (t for t in tags if t["name"] == model and "cloud" not in model.lower())
            assert tag["digest"] == digest

        verify_model()
        save()
        with server("phase1", model) as client:
            for index, item in enumerate(suite["confirmation"]):
                previous = original["confirmation"][index]
                task = freeze(client, item, replay_context=previous["baseline"]["context"])
                pair = {"case": task["case"], "locations": task["locations"]}
                report["results"].append(pair)
                for arm in (("candidate", "baseline") if index % 2 else ("baseline", "candidate")):
                    verify_model()
                    old = previous[arm]
                    assert old["budget"] == {"calls": 1, "num_predict": 1200}
                    result = pair[arm] = solve(client, task, strategies[arm], model, digest, max_tokens=LIMIT)
                    save()
                    assert old["context"] == result["context"] and old["strategy"] == result["strategy"]
                    assert old["model_call"]["messages_sha256"] == result["model_call"]["messages_sha256"]
                    assert result["model_call"]["inference"]["model"] == model
        verify_model()
    assert sha(source.read_bytes()) == report["source_sha256"]
    report.update(status="finished", finished=now(), summary=compare(report["results"]))
    save()
    print(report["summary"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--save", required=True, type=Path)
    args = parser.parse_args()
    main(args.source, args.save)
