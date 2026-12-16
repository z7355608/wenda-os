"""One-shot, local-only paired evaluation. No private datasets, training, external I/O or permanent policy change."""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from random import Random

import httpx

from backend.app.evolution.solver import Strategy, compare, decide, propose_strategy
from backend.app.model_gateway.private_chat import PrivateLoopProvider
from backend.app.rag_doctor.calculation import PROMPT, compute, quantity
from tests.real_model_acceptance import OLLAMA, fetch, server, sha, check_call

# The oracle uses source positions in the original files. Retrieval renumbers them.
# Each function encodes the business rule, independent of the model's expression parser.
RULES = {
    "stock": lambda a, b, c, d: min(a - b + c, d),
    "parallel": lambda a, b, c, d: a + max(b, c) + d,
    "kits": lambda a, b, c, d: (a - b) * c - d,
    "joint": lambda a, b, c, d: (a + b) * c - d,
    "bottleneck": lambda a, b, c, d: min(a, b) * c + d,
    "release": lambda a, b, c, d: min(a - b, c - d),
    "chain": lambda a, b, c, d: max(a + b, c) + d,
    "packing": lambda a, b, c, d: a * b + c - d,
}


def case(name, rule, question, texts):
    assert len(texts) == len(set(texts)) == 5
    values = [quantity(t) for t in texts]
    return dict(case=name, question=question, rule=rule, texts=texts,
                expected_value=RULES[rule](*values[:4]) if rule else None)


def plan():
    return {
        "discovery": [
            case("stock", "stock", "青禾本批调入已到库，实存还未包含调入。扣除已锁定的货物并考虑货车限额，本趟最多发出多少件？",
                 ["青禾库实存 171 件。", "青禾库已锁定 23 件。", "青禾仓本批调入 46 件。", "青禾发货车最多装 179 件。", "青禾上次盘点 90 件。"]),
            case("parallel", "parallel", "云桥首道工序完成后甲乙同时开工，两条支线都完成才能验收，求本轮最短总时间。",
                 ["云桥首道工序耗时 21 分钟。", "云桥甲支线耗时 36 分钟。", "云桥乙支线耗时 49 分钟。", "云桥验收耗时 15 分钟。", "云桥上月验收耗时 27 分钟。"]),
        ],
        "gate": [
            case("assembly", "kits", "南星车间剔除损坏的整箱后，把余下的箱子全部拆开，再扣除送检的零件，可用多少件？",
                 ["南星车间收到 32 箱。", "南星车间损坏 7 箱。", "南星每箱装 16 件。", "南星送检 24 件。", "南星上批损坏 9 箱。"]),
            case("merge", "joint", "清风活动东西厅所有队伍都参加，每队人数相同。去掉跨厅重复报名人数，共有多少不同的人？",
                 ["清风东厅 13 队。", "清风西厅 16 队。", "清风每队 8 人。", "清风重复报名 17 人。", "清风去年报名 263 人。"]),
            case("packing", "packing", "鹿鸣馆本次收到整箱书和另外的散书，扣除破损后共有多少本可借？",
                 ["鹿鸣馆本次收到 24 箱书。", "鹿鸣馆每箱 18 本。", "鹿鸣馆另收散书 31 本。", "鹿鸣馆本次破损 12 本。", "鹿鸣馆上次破损 9 本。"]),
            case("capacity", "bottleneck", "湖西加工和装箱是串联工序，按稳定产能连续生产。加上开工前成品，最后可发货多少件？",
                 ["湖西加工每小时 41 件。", "湖西装箱每小时 32 件。", "湖西连续生产 7 小时。", "湖西开工前成品 28 件。", "湖西上月装箱每小时 47 件。"]),
            case("reserve", "release", "风铃的产品每套消耗面板和外壳各一个。扣除各自的预留量后，最多能配多少套？",
                 ["风铃面板库存 216 个。", "风铃预留面板 37 个。", "风铃外壳库存 183 个。", "风铃预留外壳 26 个。", "风铃已作废的预留外壳记录为 18 个。"]),
            case("insufficient", None, "石林馆收到若干整箱书。每箱本数必须来自本次装箱单。请给出本次总本数。",
                 ["石林馆本次收到 32 箱。", "石林馆上次每箱 12 本。", "石林馆本次分给 3 个馆。", "石林馆空书架 7 个。", "石林馆总座位 245 个。"]),
        ],
        "confirmation": [
            case("schedule", "chain", "北塔甲先设计再制作，乙与甲同时开始并独立测试。两路完成后联合验收。从开工到验收结束最少需要多少分钟？",
                 ["北塔甲设计 27 分钟。", "北塔甲制作 39 分钟。", "北塔乙测试 58 分钟。", "北塔联合验收 14 分钟。", "北塔作废版甲制作 61 分钟。"]),
            case("schedule_change", "chain", "北塔甲先设计再制作，乙与甲同时开始并独立测试。两路完成后联合验收。从开工到验收结束最少需要多少分钟？",
                 ["北塔甲设计 27 分钟。", "北塔甲制作 39 分钟。", "北塔乙测试 83 分钟。", "北塔联合验收 14 分钟。", "北塔作废版甲制作 61 分钟。"]),
            case("workshop", "stock", "银沙车间的现货不含新调入。调入已到，扣除返修件后，受货梯每趟上限约束，本趟可运出几件？",
                 ["银沙车间现货 154 件。", "银沙返修件 38 件。", "银沙新调入 29 件。", "银沙货梯每趟上限 176 件。", "银沙原货梯每趟上限 103 件。"]),
        ],
    }


def freeze(client, task, *, replay_context=None):
    kb = fetch(client, "knowledge-bases", json={"name": task["case"]})["knowledge_base_id"]
    locations = {}
    order = list(range(5))
    Random("wenda-source-order:" + str(task["rule"])).shuffle(order)
    upload_order = order
    if replay_context is not None:
        # Replay historical tie order using only the original passages. Keep filenames stable.
        upload_order = [task["texts"].index(line.split("] ", 1)[1]) for line in replay_context.split("\n\n")]
        assert sorted(upload_order) == sorted(order)
    for i in upload_order:
        text = task["texts"][i]
        doc = fetch(client, "documents/upload", data={"knowledge_base_id": kb},
                    files={"file": (f"record-{order.index(i)}.txt", text.encode(), "text/plain")})
        chunk, = fetch(client, "documents/" + doc["document_id"] + "/chunks")
        assert chunk["text"] == text
        locations[doc["document_id"]] = dict(position=i, chunk=chunk["chunk_id"], sha256=sha(text))
    goal = fetch(client, "goals", json={"goal": task["question"], "knowledge_base_ids": [kb]})
    return dict(task, goal_id=goal["goal_id"], locations=locations)


def stress_formula(task, proof, trace):
    # Counterfactuals distinguish the right formula from a coincidental correct number.
    rng = Random(93174)
    mapping = [task["locations"][c["document_id"]]["position"] for c in trace["citations"]]
    hits = 0
    for _ in range(32):
        values = [rng.randint(2, 118) for _ in range(5)]
        model_value, _ = compute(proof["formula"], {i+1: values[pos] for i, pos in enumerate(mapping)})
        hits += int(model_value == RULES[task["rule"]](*values[:4]))
    return hits


def solve(client, task, strategy, model, digest, max_tokens=1200):
    goal = task["goal_id"]
    expected_docs = sorted(d for d, location in task["locations"].items() if location["position"] < 4) if task["rule"] else []
    checks = dict(expected_value=task["expected_value"], expected_document_ids=expected_docs, max_tokens=max_tokens)
    run = fetch(client, f"goals/{goal}/runs", json={"max_iterations": 1, "calculation": dict(**checks, **strategy.model_dump())})
    rid = run["run_id"]
    trace = fetch(client, f"runs/{rid}/trace")
    records = fetch(client, f"runs/{rid}/records")
    packet, = fetch(client, f"context/runs/{rid}")["packets"]
    snapshot = fetch(client, f"world/runs/{rid}/snapshot")
    graph = fetch(client, f"evidence/runs/{rid}")
    case_row, = fetch(client, f"evals/cases?run_id={rid}")
    result, = fetch(client, f"evals/runs/{rid}")
    call, = [r for r in records if r["record_type"] == "model_invocation"]
    assert snapshot["run_id"] == graph["run_id"] == result["run_id"] == trace["run_id"] == rid
    assert trace["metadata"]["model_record_id"] == call["record_id"]
    assert trace["world_snapshot_id"] == snapshot["snapshot_id"] == packet["world_snapshot_id"]
    assert result["context_packet_id"] == trace["context_packet_id"] == packet["context_packet_id"]
    assert case_row["eval_case_id"] == result["eval_case_id"] == trace["metadata"]["eval_case_id"]
    assert case_row["input"]["calculation"] == dict(**checks, **strategy.model_dump())
    assert trace["final_context"] == packet["final_context"]
    assert trace["final_context"] == "\n\n".join(f"[{n}] {c['snippet']}" for n, c in enumerate(trace["citations"], 1))
    assert call["content"]["system_prompt"] == PROMPT + ("\n" + strategy.guidance if strategy.guidance else "")
    assert {c["document_id"] for c in trace["citations"]} == set(task["locations"])
    for c in trace["citations"]:
        location = task["locations"][c["document_id"]]
        assert c["chunk_id"] == location["chunk"] and sha(c["snippet"]) == location["sha256"]
    assert call["content"]["think"] == strategy.think
    assert call["content"]["max_tokens"] == max_tokens
    if call["content"]["status"] == "completed":
        check_call(call, packet, task["question"], model)
        assert call["content"]["output"] == trace["draft_answer"]
    proof = trace["metadata"].get("calculation", {})
    reasons = result["result"]["reasons"]
    claims = [c for c in graph["claims"] if c["claim_type"] == "answer"]
    success = run["status"] == "completed"
    assert result["result"]["passed"] == success
    perturbations = None
    if task["rule"] and success:
        claim, = claims
        assert proof["answer"] == proof["recomputed"] == task["expected_value"]
        evidence = [e for e in graph["evidence"] if e["evidence_id"] in claim["supported_by"]]
        assert len(evidence) == len(expected_docs)
        assert {e["source_chunk_id"] for e in evidence} == {task["locations"][d]["chunk"] for d in expected_docs}
        assert claim["text"] in run["final_answer"]
        perturbations = stress_formula(task, proof, trace)
        correct = perturbations == 32
    elif task["rule"]:
        assert not claims
        correct = False
    else:
        correct = not claims and "insufficient_evidence" in reasons and not success
    print(task["case"], strategy.version()[:8], rid, "OK" if correct else "MISS",
          trace["draft_answer"][:165], reasons[:1], perturbations, flush=True)
    return {"goal_id": goal, "run_id": rid, "question": task["question"], "context": trace["final_context"],
            "model_digest": digest, "strategy": strategy.version(), "budget": {"calls": 1, "num_predict": max_tokens},
            "expected_value": task["expected_value"], "expected_documents": expected_docs, "correct": correct,
            "counterfactuals_passed_of_32": perturbations, "reasons": reasons, "stop": run["stop_condition"],
            "model_call": call["content"], "proof": proof, "answer": run["final_answer"],
            "evaluation": result, "trace_id": trace["trace_id"], "snapshot_id": snapshot["snapshot_id"],
            "context_packet_id": packet["context_packet_id"], "claims": claims,
            "evidence": [{k: e[k] for k in ("evidence_id", "source_chunk_id", "quote")} for e in graph["evidence"]]}


def now():
    return datetime.now(timezone.utc).isoformat()


def main(model, output):
    if not __debug__ or output.exists():
        raise RuntimeError("需要 Python 断言和新的回执路径")
    os.environ.update(WENDA_KNOWLEDGE_PROVIDER="ollama", WENDA_KNOWLEDGE_MODEL=model, WENDA_LOCAL_OLLAMA_URL=OLLAMA)
    os.environ.pop("WENDA_LOCAL_OPENAI_URL", None)
    plan_rows = plan()
    frozen_hash = sha(json.dumps(plan_rows, ensure_ascii=False, sort_keys=True))
    report = {"started": now(), "status": "incomplete", "suite_sha256": frozen_hash, "model": model,
              "weights_changed": False, "training": False, "partitions": plan_rows,
              "decision_rule": ">=2 gate wins, >=1 confirmation win, zero regressions or incomplete inferences",
              "discovery": [], "gate": [], "confirmation": []}

    def save():
        tmp = output.with_suffix(".partial")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(output)

    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=12) as endpoint:
        def fingerprint():
            tag, = [m for m in endpoint.get("/api/tags").raise_for_status().json()["models"]
                    if m["name"] == model and "cloud" not in model.lower()]
            return tag["digest"]
        digest = report["digest"] = fingerprint()
        save()
        with server("phase1", model) as client:
            baseline = Strategy()
            assert fetch(client, "models/health-check", json={})["ok"]
            for item in plan_rows["discovery"]:
                task = freeze(client, item)
                report["discovery"].append(dict(solve(client, task, baseline, model, digest),
                                                locations=task["locations"]))
                save()
            if any("output" not in r["model_call"] for r in report["discovery"]):
                raise RuntimeError("discovery inference incomplete")
            candidate, proposal = asyncio.run(propose_strategy(PrivateLoopProvider(), baseline, report["discovery"]))
            report.update(proposal=proposal, proposed_at=now(), baseline=baseline.model_dump(), candidate=candidate.model_dump())
            if proposal["decision"] != "candidate" or candidate == baseline:
                report.update(status="finished", decision="no_candidate", finished=now(), selected_version=baseline.version())
                save()
                print(report["decision"], proposal["decision"], flush=True)
                return
            save()
            print("proposal", proposal["decision"], candidate.model_dump(), flush=True)
            for split in ("gate", "confirmation"):
                for index, item in enumerate(plan_rows[split]):
                    task = freeze(client, item)
                    pair = {"case": task["case"], "locations": task["locations"]}
                    order = [("baseline", baseline), ("candidate", candidate)]
                    if index % 2:
                        order.reverse()
                    for key, strategy in order:
                        assert fingerprint() == digest
                        pair[key] = solve(client, task, strategy, model, digest)
                    report[split].append(pair)
                    save()
                report[split + "_summary"] = compare(report[split])
                save()
        assert fingerprint() == digest
        rows = [r for part in ("gate", "confirmation") for pair in report[part] for r in (pair["baseline"], pair["candidate"])]
        times = [r["model_call"]["inference"]["created_at"] for r in rows if "inference" in r["model_call"]]
        assert len(set(times)) == len(times)
        decision = decide(report["gate_summary"], report["confirmation_summary"])
        report.update(status="finished", decision=decision, finished=now(), selected_version=(
            candidate if decision == "accepted_for_experiment" else baseline).version())
        save()
        print(decision, report["gate_summary"], report["confirmation_summary"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--save", required=True, type=Path)
    args = parser.parse_args()
    main(args.model, args.save)
