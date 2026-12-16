from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.schemas.record import Record, RecordCreateRequest, RecordGraph, RecordGraphEdge

router = APIRouter(prefix="/api/records", tags=["records"])


@router.post("", response_model=Record)
async def create_record(request: RecordCreateRequest) -> Record:
    return get_state().add_record(request)


@router.get("/runs/{run_id}/graph", response_model=RecordGraph)
async def get_run_record_graph(run_id: str) -> RecordGraph:
    state = get_state()
    if state.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    records = state.record_store.list_by_run(run_id)
    record_ids = {record.record_id for record in records}
    edges: list[RecordGraphEdge] = []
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
    goal_id = records[0].goal_id if records else None
    return RecordGraph(
        graph_id="record_graph_%s" % run_id,
        run_id=run_id,
        goal_id=goal_id,
        records=records,
        edges=edges,
        root_record_ids=roots,
        terminal_record_ids=terminals,
    )


@router.get("/{record_id}", response_model=Record)
async def get_record(record_id: str) -> Record:
    record = get_state().record_store.get(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="record not found")
    return record
