from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

RunStatus = Literal["pending", "running", "completed", "failed", "waiting_for_human", "paused", "cancelled"]
LoopPhase = Literal["observe", "plan", "act", "verify", "record", "decide"]


class LoopRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(default_factory=lambda: new_id("run"))
    goal_id: str
    status: RunStatus = "pending"
    current_phase: LoopPhase = "observe"
    iteration: int = 0
    max_iterations: int = 5
    max_cost: Optional[float] = None
    cost_used: float = 0.0
    quality_score: Optional[float] = None
    stop_condition: Optional[str] = None
    failure_reason: Optional[str] = None
    human_approval_required: bool = False
    final_answer: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CalculationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Optional rubric. Neither label is sent to inference.
    expected_value: Optional[StrictInt] = None
    expected_document_ids: List[str] = Field(default_factory=list, max_length=5)
    guidance: str = Field(default="", max_length=420)
    think: bool = False
    max_tokens: int = Field(default=1200, ge=128, le=3000)


class RunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_iterations: int = 5
    max_cost: Optional[float] = None
    stop_condition: Optional[str] = None
    human_approval_required: bool = False
    grounding_policy_version: str = Field(default="baseline", min_length=1, max_length=128)
    must_include: List[str] = Field(default_factory=list, max_length=32)
    must_not_include: List[str] = Field(default_factory=list, max_length=32)
    calculation: Optional[CalculationRequest] = None


class RunCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checkpoint_id: str = Field(default_factory=lambda: new_id("checkpoint"))
    run_id: str
    goal_id: str
    phase: LoopPhase
    iteration: int = 0
    state: Dict[str, Any] = Field(default_factory=dict)
    record_ids: List[str] = Field(default_factory=list)
    trace_id: Optional[str] = None
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class RunReplayResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    replay_id: str = Field(default_factory=lambda: new_id("replay"))
    checkpoint_count: int = 0
    record_count: int = 0
    final_answer: Optional[str] = None
    reconstructed_phases: List[str] = Field(default_factory=list)
    deterministic: bool = True
    created_at: datetime = Field(default_factory=utc_now)


class RunForkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checkpoint_id: Optional[str] = None
    reason: str = ""


class RunCompareResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compare_id: str = Field(default_factory=lambda: new_id("compare"))
    left_run_id: str
    right_run_id: str
    record_count_delta: int = 0
    left_final_answer: Optional[str] = None
    right_final_answer: Optional[str] = None
    differing_record_types: List[str] = Field(default_factory=list)
    differing_claim_count: int = 0
    differing_evidence_count: int = 0
    summary: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
