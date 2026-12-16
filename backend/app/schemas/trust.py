from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

TrustPolicyStatus = Literal["implemented", "placeholder", "planned"]
TrustDecision = Literal["allow", "require_approval", "block", "flag"]
SandboxKind = Literal["filesystem", "cli", "openapi"]


class TrustPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: str
    name: str
    description: str
    status: TrustPolicyStatus = "implemented"
    default_decision: TrustDecision = "allow"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class TrustCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor: str = "public_api"
    action: str = "tool.invoke"
    resource: str = ""
    tool_name: Optional[str] = None
    permission_level: Optional[str] = None
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    input: Dict[str, Any] = Field(default_factory=dict)
    output: Dict[str, Any] = Field(default_factory=dict)
    max_cost: Optional[float] = None
    estimated_cost: Optional[float] = None
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID


class TrustCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool = True
    requires_approval: bool = False
    blocked_reason: Optional[str] = None
    risk_flags: List[str] = Field(default_factory=list)
    redacted_input: Dict[str, Any] = Field(default_factory=dict)
    redacted_output: Dict[str, Any] = Field(default_factory=dict)
    policy_decisions: Dict[str, Any] = Field(default_factory=dict)
    audit_record_id: Optional[str] = None


class TrustAuditRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_record_id: str = Field(default_factory=lambda: new_id("trust_audit"))
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    tool_invocation_id: Optional[str] = None
    actor: str = "system"
    action: str = "trust.check"
    resource: str = ""
    allowed: bool = True
    requires_approval: bool = False
    blocked_reason: Optional[str] = None
    risk_flags: List[str] = Field(default_factory=list)
    redacted_input: Dict[str, Any] = Field(default_factory=dict)
    redacted_output: Dict[str, Any] = Field(default_factory=dict)
    policy_decisions: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class SandboxFilesystemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["read", "list"] = "read"
    path: str
    run_id: str = "run_sandbox_filesystem"
    goal_id: str = "goal_sandbox_filesystem"
    max_output_bytes: int = 32768
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID


class SandboxCliRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    argv: List[str]
    run_id: str = "run_sandbox_cli"
    goal_id: str = "goal_sandbox_cli"
    timeout_seconds: float = 3.0
    max_output_bytes: int = 32768
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID


class SandboxOpenAPIValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    headers: Dict[str, str] = Field(default_factory=dict)
    body: Dict[str, Any] = Field(default_factory=dict)
    permission_level: str = "restricted"
    run_id: str = "run_sandbox_openapi"
    goal_id: str = "goal_sandbox_openapi"
    max_body_bytes: int = 32768
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID


class SandboxExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sandbox_kind: SandboxKind
    status: Literal["completed", "failed"]
    output: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    duration_ms: int = 0
    trust: TrustCheckResult
    tool_invocation_id: Optional[str] = None
    audit_record_id: Optional[str] = None
