from fastapi import APIRouter, Header, HTTPException

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.api.dependencies import get_loop_engine, get_state
from backend.app.evolution.experiments import BASELINE, load_policy
from backend.app.evolution.policy import PolicyChecker
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID
from backend.app.schemas.goal import GoalCreateRequest, GoalSpec
from backend.app.schemas.run import LoopRun, RunCreateRequest

router = APIRouter(prefix="/api/goals", tags=["goals"])


@router.post("", response_model=GoalSpec)
async def create_goal(
    request: GoalCreateRequest,
    x_wenda_user: str = Header(DEFAULT_USER_ID, alias="X-Wenda-User"),
    x_wenda_workspace: str = Header(DEFAULT_WORKSPACE_ID, alias="X-Wenda-Workspace"),
    x_wenda_project: str = Header(DEFAULT_PROJECT_ID, alias="X-Wenda-Project"),
) -> GoalSpec:
    compiler = GoalCompiler()
    goal = compiler.compile(request.goal, request.knowledge_base_ids)
    goal.workspace_id = x_wenda_workspace
    goal.project_id = x_wenda_project
    goal.created_by_user_id = x_wenda_user
    return get_state().add_goal(goal)


@router.get("/{goal_id}", response_model=GoalSpec)
async def get_goal(goal_id: str) -> GoalSpec:
    goal = get_state().get_goal(goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="goal not found")
    return goal


@router.post("/{goal_id}/runs", response_model=LoopRun)
async def create_goal_run(goal_id: str, request: RunCreateRequest = RunCreateRequest()) -> LoopRun:
    state = get_state()
    goal = state.get_goal(goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="goal not found")
    engine = get_loop_engine(state)
    version = request.grounding_policy_version
    if request.calculation is not None and version != BASELINE:
        raise HTTPException(status_code=422, detail="摘录核验策略不适用于跨文档计算。")
    if version != BASELINE:
        if (goal.workspace_id, goal.project_id) != (DEFAULT_WORKSPACE_ID, DEFAULT_PROJECT_ID):
            raise HTTPException(status_code=403, detail="Evolution policies are local-project only")
        try:
            engine.grounding_checker = PolicyChecker(load_policy(state.persistent_store, version))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    run = LoopRun(
        goal_id=goal.goal_id,
        max_iterations=request.max_iterations,
        max_cost=request.max_cost,
        stop_condition=request.stop_condition,
        human_approval_required=request.human_approval_required,
        workspace_id=goal.workspace_id,
        project_id=goal.project_id,
        created_by_user_id=goal.created_by_user_id,
        metadata={"grounding_policy_version": version, "must_include": request.must_include,
                  "must_not_include": request.must_not_include,
                  **({"calculation": request.calculation.model_dump()} if request.calculation else {})},
    )
    state.add_run(run)
    completed_run, trace = await engine.run(goal, run)
    state.add_run(completed_run)
    if trace is not None:
        state.add_trace(trace)
    return completed_run
