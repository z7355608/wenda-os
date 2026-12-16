from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.schemas.rag import RagDebugTrace

router = APIRouter(prefix="/api/rag-debug", tags=["rag-debug"])


@router.get("/runs/{run_id}", response_model=RagDebugTrace)
async def get_rag_debug_trace(run_id: str) -> RagDebugTrace:
    trace = get_state().get_trace(run_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="trace not found")
    return trace
