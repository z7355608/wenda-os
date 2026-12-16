from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.schemas.world import EvidenceGraph

router = APIRouter(prefix="/api/evidence", tags=["evidence"])


@router.get("/runs/{run_id}", response_model=EvidenceGraph)
async def get_run_evidence_graph(run_id: str) -> EvidenceGraph:
    if get_state().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return get_state().world_store.evidence_graph_for_run(run_id)


@router.get("/claims/{claim_id}", response_model=EvidenceGraph)
async def get_claim_evidence_graph(claim_id: str) -> EvidenceGraph:
    if get_state().world_store.get_claim(claim_id) is None:
        raise HTTPException(status_code=404, detail="claim not found")
    return get_state().world_store.evidence_graph_for_claim(claim_id)
