from collections import Counter
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.context.context_engine import ContextEngine
from backend.app.schemas.record import RecordGraph, RecordGraphEdge

router = APIRouter(prefix="/api/console", tags=["console"])


@router.get("/overview")
async def get_console_overview() -> dict:
    state = get_state()
    runs = sorted(state.runs.values(), key=lambda item: item.updated_at, reverse=True)
    approvals = state.list_approvals()
    skills = state.skill_store.list()
    suite_runs = list(state.eval_suite_runs.values())
    regression_runs = list(state.regression_runs.values())
    model_runs = list(state.model_comparison_runs.values())
    context_runs = list(state.context_strategy_comparison_runs.values())
    return {
        "manifest": state.kernel.manifest(),
        "control_dashboard": _control_dashboard(),
        "pending_approvals": [item for item in approvals if item.status == "pending"],
        "recent_runs": runs[:20],
        "verified_skills": [item for item in skills if item.status == "verified"],
        "eval_summary": {
            "eval_case_count": len(state.list_eval_cases()),
            "eval_suite_count": len(state.eval_suites),
            "eval_suite_run_count": len(suite_runs),
            "failed_eval_suite_run_count": len([item for item in suite_runs if item.status == "failed"]),
            "regression_run_count": len(regression_runs),
            "failed_regression_run_count": len([item for item in regression_runs if not item.result.passed]),
            "model_comparison_count": len(model_runs),
            "context_strategy_comparison_count": len(context_runs),
        },
        "tool_summary": {
            "tool_count": len(state.tool_specs),
            "safe_tool_count": len([item for item in state.tool_specs.values() if item.permission_level == "safe"]),
            "restricted_tool_count": len([item for item in state.tool_specs.values() if item.permission_level == "restricted"]),
            "dangerous_tool_count": len([item for item in state.tool_specs.values() if item.permission_level == "dangerous"]),
        },
        "last_activity_time": str(runs[0].updated_at) if runs else None,
    }


@router.get("/runs/{run_id}")
async def get_console_run_detail(run_id: str) -> dict:
    state = get_state()
    run = state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    packets = state.context_store.list_packets_by_run(run_id)
    quality_reports = [ContextEngine().quality_report(packet) for packet in packets]
    return {
        "run": run,
        "goal": state.get_goal(run.goal_id),
        "records": state.record_store.list_by_run(run_id),
        "trace": state.get_trace(run_id),
        "record_graph": _record_graph(run_id),
        "world_graph": state.world_store.graph_for_run(run_id),
        "evidence_graph": state.world_store.evidence_graph_for_run(run_id),
        "context_packets": packets,
        "context_quality_reports": quality_reports,
        "checkpoints": state.list_checkpoints(run_id),
    }


def _control_dashboard() -> Dict[str, Any]:
    state = get_state()
    runs = list(state.runs.values())
    goals = list(state.goals.values())
    skills = state.skill_store.list()
    approvals = state.list_approvals()
    last_activity = max([str(run.updated_at) for run in runs], default=None)
    return {
        "goals_count": len(goals),
        "runs_by_status": dict(Counter(run.status for run in runs)),
        "pending_approvals": len([approval for approval in approvals if approval.status == "pending"]),
        "verified_skills_count": len([skill for skill in skills if skill.status == "verified"]),
        "failed_runs_count": len([run for run in runs if run.status == "failed"]),
        "last_activity_time": last_activity,
    }


def _record_graph(run_id: str) -> RecordGraph:
    state = get_state()
    records = state.record_store.list_by_run(run_id)
    record_ids = {record.record_id for record in records}
    edges: List[RecordGraphEdge] = []
    depended_on: set[str] = set()
    for record in records:
        for dependency in record.depends_on:
            if dependency in record_ids:
                depended_on.add(dependency)
                edges.append(
                    RecordGraphEdge(
                        relation_type="depends_on",
                        source_record_id=record.record_id,
                        target_id=dependency,
                        target_type="record",
                    )
                )
        if record.parent_record_id and record.parent_record_id in record_ids:
            depended_on.add(record.record_id)
            edges.append(
                RecordGraphEdge(
                    relation_type="parent_of",
                    source_record_id=record.parent_record_id,
                    target_id=record.record_id,
                    target_type="record",
                )
            )
        for claim_id in record.supports:
            edges.append(
                RecordGraphEdge(
                    relation_type="supports",
                    source_record_id=record.record_id,
                    target_id=claim_id,
                    target_type="claim",
                )
            )
        for claim_id in record.contradicts:
            edges.append(
                RecordGraphEdge(
                    relation_type="contradicts",
                    source_record_id=record.record_id,
                    target_id=claim_id,
                    target_type="claim",
                )
            )
    roots = [record.record_id for record in records if not record.depends_on and not record.parent_record_id]
    terminals = [record.record_id for record in records if record.record_id not in depended_on]
    goal_id: Optional[str] = records[0].goal_id if records else None
    return RecordGraph(
        graph_id="record_graph_%s" % run_id,
        run_id=run_id,
        goal_id=goal_id,
        records=records,
        edges=edges,
        root_record_ids=roots,
        terminal_record_ids=terminals,
    )
