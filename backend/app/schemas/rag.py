from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.document import DocumentChunk

RetrievalType = Literal["keyword", "vector", "hybrid"]


class QueryRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    need_retrieval: bool
    reason: str
    target_knowledge_bases: List[str] = Field(default_factory=lambda: ["kb_default"])
    retrieval_type: RetrievalType = "hybrid"
    use_conversation_history: bool = False
    confidence: float = 0.0


class RetrievalPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    retrieval_type: RetrievalType = "hybrid"
    knowledge_base_ids: List[str] = Field(default_factory=lambda: ["kb_default"])
    top_k: int = 5
    step: int = 0


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk: DocumentChunk
    score: float
    source_title: Optional[str] = None


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    citation_id: str = Field(default_factory=lambda: new_id("cite"))
    chunk_id: str
    document_id: str
    title: str
    snippet: str
    score: float = 0.0


class GroundingResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    score: float
    citation_coverage: float
    reasons: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    suggested_next_query: Optional[str] = None


class RagDebugTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(default_factory=lambda: new_id("trace"))
    run_id: str
    raw_query: str
    query_route: Optional[QueryRoute] = None
    retrieval_plan: Optional[RetrievalPlan] = None
    raw_retrieved_chunks: List[RetrievedChunk] = Field(default_factory=list)
    reranked_chunks: List[RetrievedChunk] = Field(default_factory=list)
    final_context: str = ""
    draft_answer: str = ""
    grounding_result: Optional[GroundingResult] = None
    final_answer: str = ""
    citations: List[Citation] = Field(default_factory=list)
    context_packet_id: Optional[str] = None
    world_snapshot_id: Optional[str] = None
    eval_case_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
