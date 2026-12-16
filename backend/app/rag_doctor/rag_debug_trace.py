from typing import List, Optional

from backend.app.schemas.rag import (
    Citation,
    GroundingResult,
    QueryRoute,
    RagDebugTrace,
    RetrievalPlan,
    RetrievedChunk,
)


def build_rag_debug_trace(
    run_id: str,
    raw_query: str,
    query_route: QueryRoute,
    retrieval_plan: RetrievalPlan,
    raw_retrieved_chunks: List[RetrievedChunk],
    reranked_chunks: List[RetrievedChunk],
    final_context: str,
    draft_answer: str,
    grounding_result: Optional[GroundingResult],
    final_answer: str,
    citations: List[Citation],
    context_packet_id: str = None,
    world_snapshot_id: str = None,
    eval_case_id: str = None,
) -> RagDebugTrace:
    return RagDebugTrace(
        run_id=run_id,
        raw_query=raw_query,
        query_route=query_route,
        retrieval_plan=retrieval_plan,
        raw_retrieved_chunks=raw_retrieved_chunks,
        reranked_chunks=reranked_chunks,
        final_context=final_context,
        draft_answer=draft_answer,
        grounding_result=grounding_result,
        final_answer=final_answer,
        citations=citations,
        context_packet_id=context_packet_id,
        world_snapshot_id=world_snapshot_id,
        eval_case_id=eval_case_id,
        metadata={"context_packet_id": context_packet_id, "world_snapshot_id": world_snapshot_id,
                  "eval_case_id": eval_case_id},
    )
