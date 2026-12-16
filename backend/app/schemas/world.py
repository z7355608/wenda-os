from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.record import SourceRef

WorldEntityType = Literal[
    "user",
    "workspace",
    "project",
    "goal",
    "run",
    "agent",
    "tool",
    "skill",
    "skill_version",
    "skill_eval_run",
    "approval",
    "run_checkpoint",
    "skill_execution",
    "document",
    "chunk",
    "record",
    "evidence",
    "claim",
    "context_packet",
    "model_provider",
    "permission_policy",
    "eval_case",
    "eval_suite",
    "eval_suite_run",
    "regression_run",
    "model_comparison_run",
    "context_strategy_comparison_run",
    "skill_drift_run",
    "knowledge_base",
    "tool_invocation",
    "trust_audit",
    "mcp_server",
    "mcp_session",
    "a2a_agent_card",
    "a2a_task",
    "a2a_task_event",
    "adapter_binding",
    "document_index_version",
    "parser_diagnostic",
    "chunk_index_entry",
    "vector_index_record",
    "retrieval_eval_run",
    "world_state_snapshot",
]

WorldRelationType = Literal[
    "has_run",
    "produces_record",
    "references_evidence",
    "references_source",
    "supported_by",
    "contradicts",
    "depends_on",
    "parent_of",
    "invokes_tool",
    "derived_from",
    "verifies",
    "controls",
    "contains",
    "uses_context",
    "includes_context",
    "targets",
    "version_of",
    "evaluates",
    "rollback_to",
    "imports",
    "exports",
    "forked_from",
    "executes",
    "approved_by",
    "rejected_by",
    "checkpoint_of",
    "compares",
    "audits",
    "indexes",
    "diagnoses",
    "connects",
    "emits_event",
    "binds_adapter",
]

ClaimStatus = Literal["draft", "supported", "contradicted", "unverified"]
ClaimType = Literal["answer", "failure", "decision", "observation"]
EvidenceType = Literal["citation", "tool_output", "record", "manual", "failure"]


class WorldEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str = Field(default_factory=lambda: new_id("entity"))
    entity_type: WorldEntityType
    external_id: str
    name: str
    state: str = "active"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class WorldRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_id: str = Field(default_factory=lambda: new_id("relation"))
    relation_type: WorldRelationType
    source_entity_id: str
    target_entity_id: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(default_factory=lambda: new_id("evidence"))
    evidence_type: EvidenceType = "citation"
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    claim_id: Optional[str] = None
    source_entity_id: Optional[str] = None
    source_chunk_id: Optional[str] = None
    source_record_id: Optional[str] = None
    source_ref: str = ""
    quote: Optional[str] = None
    relevance_score: Optional[float] = None
    grounding_score: Optional[float] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    content: Dict[str, Any] = Field(default_factory=dict)
    source_refs: List[SourceRef] = Field(default_factory=list)
    confidence: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(default_factory=lambda: new_id("claim"))
    run_id: str
    goal_id: Optional[str] = None
    claim_type: ClaimType = "answer"
    text: str
    status: ClaimStatus = "draft"
    source_record_ids: List[str] = Field(default_factory=list)
    supports: List[str] = Field(default_factory=list)
    contradicts: List[str] = Field(default_factory=list)
    supported_by: List[str] = Field(default_factory=list)
    contradicted_by: List[str] = Field(default_factory=list)
    confidence: Optional[float] = None
    created_at: datetime = Field(default_factory=utc_now)


class WorldStateSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(default_factory=lambda: new_id("world_snap"))
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    entity_ids: List[str] = Field(default_factory=list)
    relation_ids: List[str] = Field(default_factory=list)
    claim_ids: List[str] = Field(default_factory=list)
    evidence_ids: List[str] = Field(default_factory=list)
    record_ids: List[str] = Field(default_factory=list)
    summary: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class WorldGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_id: str = Field(default_factory=lambda: new_id("world_graph"))
    scope_type: Literal["run", "goal"]
    scope_id: str
    goal_id: Optional[str] = None
    run_id: Optional[str] = None
    entities: List[WorldEntity] = Field(default_factory=list)
    relations: List[WorldRelation] = Field(default_factory=list)
    records: List[Dict[str, Any]] = Field(default_factory=list)
    claims: List[Claim] = Field(default_factory=list)
    evidence: List[Evidence] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)


class EvidenceGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_id: str = Field(default_factory=lambda: new_id("evidence_graph"))
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    claims: List[Claim] = Field(default_factory=list)
    evidence: List[Evidence] = Field(default_factory=list)
    relations: List[WorldRelation] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)
