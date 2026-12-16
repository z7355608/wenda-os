from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.schemas.context import ContextPacket, ContextPlan
from backend.app.storage.db import AppState
from tests.os_flow_helpers import create_os_demo_run


def test_context_packet_history_survives_restart() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_path = "%s/state.sqlite3" % tmp_dir
        state = AppState(state_db_path=db_path)
        first = ContextPacket(
            context_plan_id=ContextPlan(run_id="run_context_history", goal_id="goal_context_history").context_plan_id,
            run_id="run_context_history",
            goal_id="goal_context_history",
            plan=ContextPlan(run_id="run_context_history", goal_id="goal_context_history", strategy="evidence_first"),
            final_context="first",
        )
        second = ContextPacket(
            context_plan_id=ContextPlan(run_id="run_context_history", goal_id="goal_context_history").context_plan_id,
            run_id="run_context_history",
            goal_id="goal_context_history",
            plan=ContextPlan(run_id="run_context_history", goal_id="goal_context_history", strategy="failure_recovery"),
            final_context="second",
        )
        state.add_context_packet(first)
        state.add_context_packet(second)

        restarted = AppState(state_db_path=db_path)
        packets = restarted.context_store.list_packets_by_run("run_context_history")
        latest = restarted.context_store.get_packet_for_run("run_context_history")

        assert [packet.context_packet_id for packet in packets] == [first.context_packet_id, second.context_packet_id]
        assert latest is not None
        assert latest.context_packet_id == second.context_packet_id


def test_eval_list_apis_and_console_run_detail(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    eval_case = client.post(
        "/api/evals/cases",
        json={
            "name": "Console eval case",
            "target_type": "run",
            "target_id": flow["run"]["run_id"],
            "must_include": ["Wenda"],
            "min_grounding_score": 0.1,
        },
    ).json()
    suite = client.post(
        "/api/evals/suites",
        json={"name": "Console suite", "eval_case_ids": [eval_case["eval_case_id"]]},
    ).json()
    suite_run = client.post("/api/evals/suites/%s/runs" % suite["eval_suite_id"]).json()
    regression = client.post(
        "/api/evals/regression-runs",
        json={"baseline_score": 0.9, "candidate_score": 0.4},
    ).json()
    model = client.post(
        "/api/evals/models/compare",
        json={"prompt": "原样输出 Wenda OS", "providers": ["ollama"], "must_include": ["Wenda OS"]},
    ).json()
    context_compare = client.post(
        "/api/evals/context-strategies/compare",
        json={
            "run_id": flow["run"]["run_id"],
            "goal_id": flow["goal"]["goal_id"],
            "strategies": ["evidence_first", "token_budget"],
        },
    ).json()

    suite_runs = client.get("/api/evals/suites/%s/runs" % suite["eval_suite_id"]).json()
    all_suite_runs = client.get("/api/evals/suite-runs").json()
    regression_runs = client.get("/api/evals/regression-runs").json()
    model_runs = client.get("/api/evals/model-comparisons").json()
    context_runs = client.get("/api/evals/context-strategy-comparisons").json()
    dashboard = client.get("/api/evals/dashboard").json()
    packets = client.get("/api/context/runs/%s/packets" % flow["run"]["run_id"]).json()
    detail = client.get("/api/console/runs/%s" % flow["run"]["run_id"]).json()

    assert any(item["eval_suite_run_id"] == suite_run["eval_suite_run_id"] for item in suite_runs)
    assert any(item["eval_suite_run_id"] == suite_run["eval_suite_run_id"] for item in all_suite_runs)
    assert any(item["regression_run_id"] == regression["regression_run_id"] for item in regression_runs)
    assert model["results"][0]["result"]["passed"]
    assert model["results"][0]["metadata"]["usage"]["completion_tokens"] > 0
    assert any(item["model_comparison_run_id"] == model["model_comparison_run_id"] for item in model_runs)
    assert any(
        item["context_strategy_comparison_run_id"] == context_compare["context_strategy_comparison_run_id"]
        for item in context_runs
    )
    assert dashboard["eval_suite_run_count"] >= 1
    assert packets
    assert detail["run"]["run_id"] == flow["run"]["run_id"]
    assert detail["trace"]["run_id"] == flow["run"]["run_id"]
    assert detail["record_graph"]["records"]
    assert detail["world_graph"]["entities"]
    assert detail["evidence_graph"]["claims"]
    assert detail["context_packets"]
    assert detail["context_quality_reports"]


def test_console_overview_and_static_assets_are_local() -> None:
    client = TestClient(create_app())

    overview = client.get("/api/console/overview")
    html = client.get("/console")
    html_slash = client.get("/console/")
    css = client.get("/console/assets/console.css")
    js = client.get("/console/assets/console.js")

    assert overview.status_code == 200
    overview_json = overview.json()
    assert "manifest" in overview_json
    assert "control_dashboard" in overview_json
    assert "eval_summary" in overview_json
    assert html.status_code == 200
    assert html_slash.status_code == 200
    assert css.status_code == 200
    assert js.status_code == 200
    assert 'data-page="tasks"' in html.text
    assert 'data-page="versions"' in html.text
    system = client.get("/console/system")
    assert system.status_code == 200
    body = system.text
    for element_id in (
        "console-root",
        "overview",
        "goal-workspace",
        "run-timeline",
        "trace-console",
        "record-ledger",
        "evidence-graph",
        "context-inspector",
        "approval-inbox",
        "skill-foundry",
        "tool-governance",
        "eval-dashboard",
    ):
        assert 'id="%s"' % element_id in body
    combined_assets = body + css.text + js.text
    assert "https://" not in combined_assets
    assert "http://" not in combined_assets
    assert "cdn" not in combined_assets.lower()


def test_console_approval_action_api_flow(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    restricted = client.post(
        "/api/tools/invoke",
        json={
            "tool_name": "mcp_adapter",
            "run_id": flow["run"]["run_id"],
            "input": {"goal_id": flow["goal"]["goal_id"]},
        },
    ).json()
    approvals = client.get("/api/approvals").json()
    approval = next(
        item for item in approvals
        if item["action_ref"] == "mcp_adapter"
        and item["run_id"] == flow["run"]["run_id"]
        and item["status"] == "pending"
    )
    approved = client.post("/api/approvals/%s/approve" % approval["approval_id"], json={"reason": "console test"}).json()
    refreshed_overview = client.get("/api/console/overview").json()

    assert restricted["status"] == "failed"
    assert approved["status"] == "approved"
    assert "pending_approvals" in refreshed_overview


def test_phase10_legacy_paths_remain_untouched() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (root / relative_path).exists()
