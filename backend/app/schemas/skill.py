from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.evaluation import EvaluationResult
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

SkillStatus = Literal["draft", "verified", "deprecated"]
SkillVersionAction = Literal["created", "updated", "verified", "rollback", "imported"]


class SkillStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: int
    name: str
    record_type: str
    phase: str
    description: str


class SkillPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: str = Field(default_factory=lambda: new_id("skill"))
    name: str
    description: str = ""
    created_from_runs: List[str] = Field(default_factory=list)
    applicable_when: List[str] = Field(default_factory=list)
    steps: List[SkillStep] = Field(default_factory=list)
    required_tools: List[str] = Field(default_factory=list)
    required_context: List[str] = Field(default_factory=list)
    eval_cases: List[str] = Field(default_factory=list)
    failure_modes: List[str] = Field(default_factory=list)
    version: str = "0.1.0"
    current_version_id: Optional[str] = None
    source_run_ids: List[str] = Field(default_factory=list)
    source_record_ids: List[str] = Field(default_factory=list)
    source_claim_ids: List[str] = Field(default_factory=list)
    source_evidence_ids: List[str] = Field(default_factory=list)
    required_capabilities: List[str] = Field(default_factory=list)
    compatibility: Dict[str, Any] = Field(default_factory=dict)
    provenance: Dict[str, Any] = Field(default_factory=dict)
    status: SkillStatus = "draft"
    portable: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class SkillVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_version_id: str = Field(default_factory=lambda: new_id("skill_ver"))
    skill_id: str
    version: str
    action: SkillVersionAction = "created"
    snapshot: SkillPackage
    reason: str = ""
    created_from_version_id: Optional[str] = None
    created_by: str = "system"
    immutable: Literal[True] = True
    created_at: datetime = Field(default_factory=utc_now)


class SkillEvalRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_eval_run_id: str = Field(default_factory=lambda: new_id("skill_eval"))
    skill_id: str
    skill_version_id: Optional[str] = None
    eval_case_ids: List[str] = Field(default_factory=list)
    result: EvaluationResult
    lifecycle_run_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class SkillExportPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "wenda-os.skill.v1"
    skill: SkillPackage
    versions: List[SkillVersion] = Field(default_factory=list)
    eval_runs: List[SkillEvalRun] = Field(default_factory=list)
    eval_cases: List[Dict[str, Any]] = Field(default_factory=list)
    provenance_summary: Dict[str, Any] = Field(default_factory=dict)
    checksum: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class SkillFromRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    name: str = ""
    description: str = ""


class SkillFromRunsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_ids: List[str]
    name: str = ""
    description: str = ""


class SkillVersionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Optional[str] = None
    reason: str = ""
    updates: Dict[str, Any] = Field(default_factory=dict)


class SkillEvalRunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_case_ids: List[str] = Field(default_factory=list)


class SkillVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_score: float = 0.8


class SkillRollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_version_id: str
    reason: str = ""


class SkillImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package: SkillExportPackage


SkillExecutionStatus = Literal["pending", "running", "waiting_for_human", "completed", "failed"]


class SkillExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = ""
    max_iterations: int = 3


class SkillExecutionRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(default_factory=lambda: new_id("skill_exec"))
    skill_id: str
    run_id: Optional[str] = None
    status: SkillExecutionStatus = "pending"
    approval_ids: List[str] = Field(default_factory=list)
    result_summary: str = ""
    trace_id: Optional[str] = None
    record_ids: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class SkillExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str
    skill_id: str
    run_id: Optional[str] = None
    status: SkillExecutionStatus
    approval_ids: List[str] = Field(default_factory=list)
    result_summary: str = ""
    trace_id: Optional[str] = None
    record_ids: List[str] = Field(default_factory=list)
