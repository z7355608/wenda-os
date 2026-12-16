from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

ContextSourceType = Literal[
    "document_chunk",
    "evidence_record",
    "decision_record",
    "failure_record",
    "tool_output",
    "conversation_turn",
    "user_preference",
    "skill_instruction",
    "eval_result",
    "world_state_snapshot",
    "record",
    "citation",
    "claim",
    "evidence",
    "record_graph",
    "evidence_graph",
]
ContextStrategy = Literal["evidence_first", "recency_first", "token_budget", "failure_recovery"]


class ContextBudget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_tokens: int = 4000
    max_records: int = 8
    max_sources: int = 12
    max_chunks: int = 8
    max_conflicts: int = 0
    estimated_tokens: int = 0


class ContextSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(default_factory=lambda: new_id("ctx_src"))
    source_type: ContextSourceType
    ref_id: str
    required: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)
    reason: str
    evidence_level: str = "unknown"
    freshness: str = "current_run"
    verified: bool = False
    token_estimate: int = 0
    content: Dict[str, Any] = Field(default_factory=dict)


class ContextPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_plan_id: str = Field(default_factory=lambda: new_id("ctx_plan"))
    goal_id: Optional[str] = None
    run_id: Optional[str] = None
    phase: str = "act"
    intent: str = ""
    strategy: ContextStrategy = "evidence_first"
    sources: List[ContextSource] = Field(default_factory=list)
    budget: ContextBudget = Field(default_factory=ContextBudget)
    quality_constraints: Dict[str, Any] = Field(default_factory=dict)
    sources_requested: List[ContextSourceType] = Field(default_factory=list)
    required_source_types: List[ContextSourceType] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class ContextTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected_source_ids: List[str] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    conflicts: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    token_cost: int = 0


class ContextPacket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_packet_id: str = Field(default_factory=lambda: new_id("ctx_packet"))
    context_plan_id: str
    goal_id: Optional[str] = None
    run_id: Optional[str] = None
    phase: str = "act"
    plan: ContextPlan
    sources: List[ContextSource] = Field(default_factory=list)
    content: Dict[str, Any] = Field(default_factory=dict)
    token_estimate: int = 0
    final_context: str = ""
    trace: ContextTrace = Field(default_factory=ContextTrace)
    world_snapshot_id: Optional[str] = None
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class ContextConflict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflict_id: str = Field(default_factory=lambda: new_id("ctx_conflict"))
    source_ids: List[str] = Field(default_factory=list)
    reason: str
    severity: Literal["low", "medium", "high"] = "medium"


class ContextQualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_packet_id: str
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    token_usage: int = 0
    max_tokens: int = 0
    source_count: int = 0
    citation_coverage: float = 0.0
    evidence_coverage: float = 0.0
    stale_source_count: int = 0
    conflicting_source_count: int = 0
    missing_required_source_types: List[ContextSourceType] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    score: float = 0.0


class ContextPacketCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    left_context_packet_id: str
    right_context_packet_id: str


class ContextPacketCompareResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    left_context_packet_id: str
    right_context_packet_id: str
    shared_source_refs: List[str] = Field(default_factory=list)
    added_source_refs: List[str] = Field(default_factory=list)
    removed_source_refs: List[str] = Field(default_factory=list)
    token_delta: int = 0
    evidence_coverage_delta: float = 0.0
    conflict_delta: int = 0
    stale_source_delta: int = 0
    final_context_changed: bool = False


class ContextPlanCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_id: Optional[str] = None
    run_id: Optional[str] = None
    phase: str = "act"
    intent: str = ""
    strategy: ContextStrategy = "evidence_first"
    budget: ContextBudget = Field(default_factory=ContextBudget)
    sources_requested: List[ContextSourceType] = Field(default_factory=list)
    required_source_types: List[ContextSourceType] = Field(default_factory=list)
    quality_constraints: Dict[str, Any] = Field(default_factory=dict)


class ContextBuildRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    final_context: str = ""
    source_refs: List[str] = Field(default_factory=list)
