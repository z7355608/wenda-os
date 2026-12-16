from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now


class KnowledgeBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str = Field(default_factory=lambda: new_id("kb"))
    name: str
    description: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class KnowledgeBaseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class KnowledgeBaseHealthReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    status: str
    document_count: int = 0
    indexed_document_count: int = 0
    failed_document_count: int = 0
    chunk_count: int = 0
    empty_chunk_count: int = 0
    total_tokens: int = 0
    average_chunk_tokens: float = 0.0
    embedding_coverage: float = 0.0
    stale_index_count: int = 0
    duplicate_chunk_count: int = 0
    parser_warning_count: int = 0
    compaction_candidate_count: int = 0
    warnings: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class RetrievalQualityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    top_k: int = 5
    retrieval_type: str = "hybrid"
    expected_chunk_ids: List[str] = Field(default_factory=list)


class RetrievalQualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    query: str
    retrieval_type: str = "hybrid"
    adapter_used: str = "hybrid"
    top_k: int = 5
    retrieved_chunk_ids: List[str] = Field(default_factory=list)
    scores: Dict[str, float] = Field(default_factory=dict)
    score_breakdown: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    expected_chunk_ids: List[str] = Field(default_factory=list)
    hit_count: int = 0
    recall_at_k: Optional[float] = None
    citation_coverage: float = 0.0
    citation_ready: bool = False
    warnings: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class KnowledgeBaseIndexStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    document_count: int = 0
    active_index_version_count: int = 0
    active_chunk_count: int = 0
    inactive_chunk_count: int = 0
    vector_record_count: int = 0
    stale_document_ids: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class IndexCompactionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str
    compacted: bool
    removed_chunk_count: int = 0
    removed_index_entry_count: int = 0
    removed_vector_record_count: int = 0
    preserved_tombstone_count: int = 0


class RetrievalEvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_case_id: str = Field(default_factory=lambda: new_id("retrieval_eval_case"))
    name: str = "Retrieval quality eval"
    query: str
    expected_chunk_ids: List[str] = Field(default_factory=list)
    expected_document_ids: List[str] = Field(default_factory=list)
    top_k: int = 5
    min_recall_at_k: float = 0.8
    min_citation_coverage: float = 0.8


class RetrievalEvalRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_run_id: str = Field(default_factory=lambda: new_id("retrieval_eval_run"))
    knowledge_base_id: str
    eval_case: RetrievalEvalCase
    report: RetrievalQualityReport
    passed: bool
    record_id: Optional[str] = None
    run_id: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
