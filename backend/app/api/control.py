from collections import Counter
from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_WORKSPACE_ID
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.run import LoopRun

router = APIRouter(prefix="/api/control", tags=["control"])


@router.get("/runs", response_model=list[LoopRun])
async def list_control_runs(
    x_wenda_workspace: str = Header(DEFAULT_WORKSPACE_ID, alias="X-Wenda-Workspace"),
    x_wenda_project: str = Header(DEFAULT_PROJECT_ID, alias="X-Wenda-Project"),
) -> list[LoopRun]:
    return _scoped_runs(x_wenda_workspace, x_wenda_project)


@router.post("/runs/{run_id}/pause", response_model=LoopRun)
async def pause_run(run_id: str) -> LoopRun:
    return _transition_run(run_id, "paused", "control.pause")


@router.post("/runs/{run_id}/resume", response_model=LoopRun)
async def resume_run(run_id: str) -> LoopRun:
    return _transition_run(run_id, "pending", "control.resume")


@router.post("/runs/{run_id}/cancel", response_model=LoopRun)
async def cancel_run(run_id: str) -> LoopRun:
    return _transition_run(run_id, "cancelled", "control.cancel")


@router.post("/runs/{run_id}/retry", response_model=LoopRun)
async def retry_run(run_id: str) -> LoopRun:
    run = _transition_run(run_id, "pending", "control.retry")
    run.failure_reason = None
    run.stop_condition = None
    return get_state().add_run(run)


@router.get("/queue", response_model=list[LoopRun])
async def get_queue(
    x_wenda_workspace: str = Header(DEFAULT_WORKSPACE_ID, alias="X-Wenda-Workspace"),
    x_wenda_project: str = Header(DEFAULT_PROJECT_ID, alias="X-Wenda-Project"),
) -> list[LoopRun]:
    return [run for run in _scoped_runs(x_wenda_workspace, x_wenda_project) if run.status == "pending"]


@router.get("/dashboard")
async def get_dashboard(
    x_wenda_workspace: str = Header(DEFAULT_WORKSPACE_ID, alias="X-Wenda-Workspace"),
    x_wenda_project: str = Header(DEFAULT_PROJECT_ID, alias="X-Wenda-Project"),
) -> dict:
    state = get_state()
    runs = _scoped_runs(x_wenda_workspace, x_wenda_project)
    goals = [
        goal for goal in state.goals.values()
        if goal.workspace_id == x_wenda_workspace and goal.project_id == x_wenda_project
    ]
    skills = [
        skill for skill in state.skill_store.list()
        if skill.workspace_id == x_wenda_workspace and skill.project_id == x_wenda_project
    ]
    approvals = state.list_approvals(workspace_id=x_wenda_workspace, project_id=x_wenda_project)
    last_activity = None
    if runs:
        last_activity = max(str(run.updated_at) for run in runs)
    return {
        "workspace_id": x_wenda_workspace,
        "project_id": x_wenda_project,
        "goals_count": len(goals),
        "runs_by_status": dict(Counter(run.status for run in runs)),
        "pending_approvals": len([approval for approval in approvals if approval.status == "pending"]),
        "verified_skills_count": len([skill for skill in skills if skill.status == "verified"]),
        "failed_runs_count": len([run for run in runs if run.status == "failed"]),
        "last_activity_time": last_activity,
    }


def _scoped_runs(workspace_id: str, project_id: str) -> list[LoopRun]:
    return [
        run for run in get_state().runs.values()
        if run.workspace_id == workspace_id and run.project_id == project_id
    ]


def _transition_run(run_id: str, status: str, action: str) -> LoopRun:
    state = get_state()
    run = state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    run.status = status  # type: ignore[assignment]
    run.updated_at = utc_now()
    state.add_run(run)
    state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=run.goal_id,
            record_type="decision",
            phase="external",
            created_by="system",
            visibility="internal",
            content={"action": action, "status": status},
            workspace_id=run.workspace_id,
            project_id=run.project_id,
            created_by_user_id=run.created_by_user_id,
        )
    )
    return run
