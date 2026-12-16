from typing import Optional

from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.schemas.world import (
    WorldEntity,
    WorldEntityType,
    WorldGraph,
    WorldRelation,
    WorldRelationType,
    WorldStateSnapshot,
)

router = APIRouter(prefix="/api/world", tags=["world"])


@router.get("/entities", response_model=list[WorldEntity])
async def list_world_entities(
    entity_type: Optional[WorldEntityType] = None,
    external_id: Optional[str] = None,
    run_id: Optional[str] = None,
    goal_id: Optional[str] = None,
) -> list[WorldEntity]:
    return get_state().world_store.list_entities(
        entity_type=entity_type,
        external_id=external_id,
        run_id=run_id,
        goal_id=goal_id,
    )


@router.get("/graph-db/status")
async def graph_database_status() -> dict:
    return get_state().graph_db.stats()


@router.get("/relations", response_model=list[WorldRelation])
async def list_world_relations(
    relation_type: Optional[WorldRelationType] = None,
    source_entity_id: Optional[str] = None,
    target_entity_id: Optional[str] = None,
    run_id: Optional[str] = None,
    goal_id: Optional[str] = None,
) -> list[WorldRelation]:
    return get_state().world_store.list_relations(
        relation_type=relation_type,
        source_entity_id=source_entity_id,
        target_entity_id=target_entity_id,
        run_id=run_id,
        goal_id=goal_id,
    )


@router.get("/goals/{goal_id}/graph", response_model=WorldGraph)
async def get_goal_world_graph(goal_id: str) -> WorldGraph:
    if get_state().get_goal(goal_id) is None:
        raise HTTPException(status_code=404, detail="goal not found")
    return get_state().world_store.graph_for_goal(goal_id)


@router.get("/runs/{run_id}/graph", response_model=WorldGraph)
async def get_run_world_graph(run_id: str) -> WorldGraph:
    if get_state().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return get_state().world_store.graph_for_run(run_id)


@router.get("/runs/{run_id}/snapshot", response_model=WorldStateSnapshot)
async def get_world_snapshot(run_id: str, snapshot_id: Optional[str] = None) -> WorldStateSnapshot:
    state = get_state()
    trace = state.get_trace(run_id)
    snapshot = state.world_store.get_snapshot_for_run(
        run_id, snapshot_id or (trace.world_snapshot_id if trace else None),
    )
    if snapshot is None:
        raise HTTPException(status_code=404, detail="world snapshot not found")
    return snapshot
