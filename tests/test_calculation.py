"""Pure validator and promotion-rule tests. No substitute inference service."""
import pytest

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.evolution.solver import compare, decide
from backend.app.rag_doctor.calculation import compute, quantity, verify_calculation
from backend.app.schemas.rag import Citation


def test_single_quantity_contract():
    assert quantity("成品数量 35 件。") == 35
    assert quantity("已锁定 0 件。") == 0
    for text in ("没有数量", "有 1.5 吨", "仓 2 有 300 件", "去年 22 万件。", "- 18 件", "33%", "总数 18\n其中已扣预留",
                 "负 18 件", "2 百件", "2026年"):
        with pytest.raises(ValueError):
            quantity(text)


@pytest.mark.parametrize("bad", [
    "[4]+[1]", "[2]+[0]", "15+[1]", "[1]*[2]+6", "[1]/[2]", "[1]**[2]", "[1]-[1]",
    "max([1])", "[1][2]", "min([1],[2],[1])", "[1]+([2]", "[1]*[2]*[2]*[2]*[2]*[2]",
])
def test_unsupported_or_out_of_range_expressions_fail(bad):
    with pytest.raises(ValueError):
        compute(bad, {1: 1000, 2: 1000})


def test_known_formula_also_requires_the_blind_expected_value_and_evidence():
    refs = [Citation(chunk_id=str(n), document_id="d" + str(n), title="source", snippet=f"库存 {value} 件。")
            for n, value in enumerate((80, 41, 138), 1)]
    rubric = {"expected_document_ids": ["d1", "d2", "d3"], "expected_value": 121}
    valid = '{"formula":"min([1]+[2], [3])", "answer":121}'
    proof, answer, checked = verify_calculation(valid, refs, rubric)
    assert checked.passed and proof["recomputed"] == 121 and "121" in answer
    for checks in ({}, {"expected_value": 121}, {"expected_document_ids": rubric["expected_document_ids"]}):
        _, answer, checked = verify_calculation(valid, refs, checks)
        assert "仅复算" in answer and not checked.passed and checked.reasons == ["calculation_review_required"]
    for raw, reason in [
        (valid.replace("121", "122"), "arithmetic_mismatch"),
        ('{"formula":"[1]+[2]","answer":121}', "source_set_mismatch"),
        ('{"formula":"[1]+[2]+[3]-[3]","answer":121}', "ineffective_reference"),
        ('{"formula":"max([1]+[2],[3])","answer":138}', "expected_value_mismatch"),
        ('{"formula":"[1]+[2]","answer":false}', "invalid_calculation_output"),
        ('{"formula":"[1]+[2]","answer":0,"answer":121}', "duplicate_key"),
        ('证据不足', "insufficient_evidence"),
    ]:
        _, final, result = verify_calculation(raw, refs, rubric)
        assert not final and not result.passed and result.reasons == [reason]


def test_gate_never_approves_regressions_incomplete_or_nonreplicated_gains():
    with pytest.raises(ValueError, match="distinct fixed strategies"):
        compare([dict(case="same", baseline={"strategy": "v1"}, candidate={"strategy": "v1"})])
    gate = dict(n=6, wins=["A", "B"], regressions=[], incomplete=[])
    confirmation = dict(n=3, wins=["X"], regressions=[], incomplete=[])
    assert decide(gate, confirmation) == "accepted_for_experiment"
    assert decide(gate, dict(confirmation, wins=[])) == "rejected"
    assert decide(dict(gate, regressions=["C"]), confirmation) == "rejected"
    assert decide(gate, dict(confirmation, incomplete=["Z"])) == "inconclusive"


def test_single_capability_query_must_not_trigger_a_three_part_audit():
    compiler = GoalCompiler()
    query = "请再次根据项目文档总结闻达核心能力。"
    assert not compiler.wants_project_audit(query)
    assert compiler.compile(query, ["project"]).user_intent == query
    assert compiler.wants_project_audit("请分析项目的核心能力、过时原因和改造方向。")


def test_live_unlabelled_calculation_awaits_review_and_labeled_run_links_sources(live_ollama, phase1_state):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    from tests.phase1_http_demo import fetch
    from tests.real_model_acceptance import check_call

    with TestClient(create_app()) as client:
        kb = fetch(client, "knowledge-bases", json={"name": "北堤库存"})["knowledge_base_id"]
        docs = [fetch(client, "documents/upload", data={"knowledge_base_id": kb},
                      files={"file": (f"stock-{n}.txt", text.encode(), "text/plain")})["document_id"]
                for n, text in enumerate(("北堤东库库存 12 件。", "北堤西库库存 25 件。"))]
        question = "北堤东库和西库的库存相加，总计多少件？"
        goal = fetch(client, "goals", json={"goal": question, "knowledge_base_ids": [kb]})["goal_id"]
        inputs = set()
        for rubric in ({}, {"expected_value": 37, "expected_document_ids": docs}):
            run = fetch(client, f"goals/{goal}/runs", json={"calculation": rubric, "max_iterations": 1})
            rid = run["run_id"]
            packet, = fetch(client, f"context/runs/{rid}")["packets"]
            record, = [r for r in fetch(client, f"runs/{rid}/records") if r["record_type"] == "model_invocation"]
            inputs.add(check_call(record, packet, question, live_ollama)["messages_sha256"])
            claims = fetch(client, f"evidence/runs/{rid}")["claims"]
            result, = fetch(client, f"evals/runs/{rid}")
            assert result["result"]["passed"] is bool(rubric)
            if rubric:
                assert run["status"] == "completed" and len(claims) == 1
                assert len(claims[0]["supported_by"]) == 2 and "37" in claims[0]["text"]
            else:
                assert run["status"] == "waiting_for_human" and not claims
                assert run["human_approval_required"] and "仅复算" in run["final_answer"]
        assert len(inputs) == 1
