from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.core.time import utc_now
from backend.app.schemas.rag import RagDebugTrace
from backend.app.schemas.record import Record, RecordCreateRequest
from backend.app.schemas.run import (
    LoopRun,
    RunCheckpoint,
    RunCompareResult,
    RunForkRequest,
    RunReplayResult,
)

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("/compare", response_model=RunCompareResult)
async def compare_runs(left_run_id: str, right_run_id: str) -> RunCompareResult:
    state = get_state()
    left = state.get_run(left_run_id)
    right = state.get_run(right_run_id)
    if left is None or right is None:
        raise HTTPException(status_code=404, detail="run not found")
    left_records = state.record_store.list_by_run(left_run_id)
    right_records = state.record_store.list_by_run(right_run_id)
    left_claims = state.world_store.list_claims(run_id=left_run_id)
    right_claims = state.world_store.list_claims(run_id=right_run_id)
    left_evidence = state.world_store.list_evidence(run_id=left_run_id)
    right_evidence = state.world_store.list_evidence(run_id=right_run_id)
    result = RunCompareResult(
        left_run_id=left_run_id,
        right_run_id=right_run_id,
        record_count_delta=len(right_records) - len(left_records),
        left_final_answer=left.final_answer,
        right_final_answer=right.final_answer,
        differing_record_types=sorted(
            set(record.record_type for record in left_records)
            ^ set(record.record_type for record in right_records)
        ),
        differing_claim_count=abs(len(right_claims) - len(left_claims)),
        differing_evidence_count=abs(len(right_evidence) - len(left_evidence)),
        summary={
            "left_records": len(left_records),
            "right_records": len(right_records),
            "left_claims": len(left_claims),
            "right_claims": len(right_claims),
            "left_evidence": len(left_evidence),
            "right_evidence": len(right_evidence),
        },
    )
    state.add_record(
        RecordCreateRequest(
            run_id=left_run_id,
            goal_id=left.goal_id,
            record_type="run_compare",
            phase="external",
            created_by="system",
            visibility="internal",
            content=result.model_dump(mode="json"),
            workspace_id=left.workspace_id,
            project_id=left.project_id,
            created_by_user_id=left.created_by_user_id,
        )
    )
    left_entity = state.world_store.get_entity_by_external("run", left_run_id)
    right_entity = state.world_store.get_entity_by_external("run", right_run_id)
    if left_entity is not None and right_entity is not None:
        state.world_store.add_relation("compares", left_entity.entity_id, right_entity.entity_id)
    return result


@router.get("/{run_id}", response_model=LoopRun)
async def get_run(run_id: str) -> LoopRun:
    run = get_state().get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.get("/{run_id}/records", response_model=list[Record])
async def get_run_records(run_id: str) -> list[Record]:
    if get_state().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return get_state().record_store.list_by_run(run_id)


@router.get("/{run_id}/trace", response_model=RagDebugTrace)
async def get_run_trace(run_id: str) -> RagDebugTrace:
    trace = get_state().get_trace(run_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="trace not found")
    return trace


@router.get("/{run_id}/checkpoints", response_model=list[RunCheckpoint])
async def get_run_checkpoints(run_id: str) -> list[RunCheckpoint]:
    if get_state().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return get_state().list_checkpoints(run_id)


@router.post("/{run_id}/replay", response_model=RunReplayResult)
async def replay_run(run_id: str) -> RunReplayResult:
    state = get_state()
    run = state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    checkpoints = state.list_checkpoints(run_id)
    records = state.record_store.list_by_run(run_id)
    result = RunReplayResult(
        run_id=run_id,
        checkpoint_count=len(checkpoints),
        record_count=len(records),
        final_answer=run.final_answer,
        reconstructed_phases=[checkpoint.phase for checkpoint in checkpoints],
    )
    state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=run.goal_id,
            record_type="run_replay",
            phase="external",
            created_by="system",
            visibility="internal",
            content=result.model_dump(mode="json"),
            workspace_id=run.workspace_id,
            project_id=run.project_id,
            created_by_user_id=run.created_by_user_id,
        )
    )
    return result


@router.post("/{run_id}/fork", response_model=LoopRun)
async def fork_run(run_id: str, request: RunForkRequest = RunForkRequest()) -> LoopRun:
    state = get_state()
    source = state.get_run(run_id)
    if source is None:
        raise HTTPException(status_code=404, detail="run not found")
    checkpoint = None
    if request.checkpoint_id:
        checkpoint = state.get_checkpoint(request.checkpoint_id)
        if checkpoint is None or checkpoint.run_id != run_id:
            raise HTTPException(status_code=404, detail="checkpoint not found")
    else:
        checkpoints = state.list_checkpoints(run_id)
        checkpoint = checkpoints[-1] if checkpoints else None
    forked = LoopRun(
        goal_id=source.goal_id,
        status="pending",
        current_phase=checkpoint.phase if checkpoint else "observe",
        iteration=checkpoint.iteration if checkpoint else 0,
        max_iterations=source.max_iterations,
        max_cost=source.max_cost,
        stop_condition=source.stop_condition,
        human_approval_required=source.human_approval_required,
        metadata={
            "forked_from_run_id": source.run_id,
            "checkpoint_id": checkpoint.checkpoint_id if checkpoint else None,
            "reason": request.reason,
        },
        workspace_id=source.workspace_id,
        project_id=source.project_id,
        created_by_user_id=source.created_by_user_id,
        updated_at=utc_now(),
    )
    state.add_run(forked)
    state.add_record(
        RecordCreateRequest(
            run_id=forked.run_id,
            goal_id=forked.goal_id,
            record_type="run_fork",
            phase="external",
            created_by="system",
            visibility="internal",
            content={"forked_from_run_id": source.run_id, "checkpoint_id": checkpoint.checkpoint_id if checkpoint else None},
            workspace_id=forked.workspace_id,
            project_id=forked.project_id,
            created_by_user_id=forked.created_by_user_id,
        )
    )
    forked_entity = state.world_store.get_entity_by_external("run", forked.run_id)
    source_entity = state.world_store.get_entity_by_external("run", source.run_id)
    if forked_entity is not None and source_entity is not None:
        state.world_store.add_relation("forked_from", forked_entity.entity_id, source_entity.entity_id)
    return forked
