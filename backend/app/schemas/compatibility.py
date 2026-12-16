from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.evaluation import EvaluationResult
from backend.app.schemas.kernel import CapabilityStatus
from backend.app.schemas.record import RecordCreator, RecordPhase, SourceRef
from backend.app.schemas.run import RunStatus
from backend.app.schemas.tool import PermissionLevel

AdapterKind = Literal["model", "tool_protocol", "agent_framework", "agent_protocol", "data_source"]


class CompatibilityAdapter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str = Field(default_factory=lambda: new_id("adapter"))
    name: str
    kind: AdapterKind
    protocol: str
    status: CapabilityStatus = "placeholder"
    can_execute: bool = False
    notes: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


ExternalTraceEventType = Literal[
    "trace",
    "model",
    "tool",
    "retrieval",
    "evidence",
    "decision",
    "failure",
    "verification",
    "state",
    "context",
]


class ExternalTraceEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(default_factory=lambda: new_id("ext_event"))
    event_type: ExternalTraceEventType = "trace"
    phase: RecordPhase = "external"
    created_by: RecordCreator = "agent"
    tool_name: Optional[str] = None
    model: Optional[str] = None
    status: Optional[str] = None
    input: Dict[str, Any] = Field(default_factory=dict)
    output: Dict[str, Any] = Field(default_factory=dict)
    content: Dict[str, Any] = Field(default_factory=dict)
    source_refs: List[SourceRef] = Field(default_factory=list)
    claim: Optional[str] = None
    evidence: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class ExternalRunImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: Optional[str] = None
    external_run_id: str = Field(default_factory=lambda: new_id("external_run"))
    external_goal_id: Optional[str] = None
    goal: str
    status: RunStatus = "completed"
    final_answer: Optional[str] = None
    knowledge_base_ids: List[str] = Field(default_factory=list)
    events: List[ExternalTraceEvent] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ExternalToolRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    capability: str
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    permission_level: PermissionLevel = "restricted"
    requires_human_approval: Optional[bool] = None
    side_effect: bool = False
    allowed_callers: List[str] = Field(default_factory=list)
    protocol: str = "external"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AdapterImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str
    status: Literal["completed", "failed"]
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    record_ids: List[str] = Field(default_factory=list)
    tool_invocation_record_ids: List[str] = Field(default_factory=list)
    model_invocation_record_ids: List[str] = Field(default_factory=list)
    claim_ids: List[str] = Field(default_factory=list)
    evidence_ids: List[str] = Field(default_factory=list)
    world_snapshot_id: Optional[str] = None
    trace_id: Optional[str] = None
    eval_result: EvaluationResult
    errors: List[str] = Field(default_factory=list)


class CompatibilityHealthResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str
    status: Literal["implemented", "degraded", "failed"]
    can_execute: bool = False
    checks: Dict[str, Any] = Field(default_factory=dict)
    message: str = ""


MCPServerStatus = Literal["registered", "connected", "degraded", "disabled"]
MCPTransport = Literal["stdio", "http", "sse", "local"]


class MCPResourceDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uri: str
    name: str
    description: str = ""
    mime_type: str = "application/json"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class MCPPromptDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    arguments: List[Dict[str, Any]] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class MCPToolDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    permission_level: PermissionLevel = "restricted"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class MCPServerRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_id: str = Field(default_factory=lambda: new_id("mcp_server"))
    name: str
    transport: MCPTransport = "http"
    base_url: str = ""
    status: MCPServerStatus = "registered"
    tool_policy: PermissionLevel = "restricted"
    resources: List[MCPResourceDescriptor] = Field(default_factory=list)
    prompts: List[MCPPromptDescriptor] = Field(default_factory=list)
    tools: List[MCPToolDescriptor] = Field(default_factory=list)
    capabilities_snapshot: Dict[str, Any] = Field(default_factory=dict)
    last_probe_result: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MCPServerConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_id: str
    status: MCPServerStatus = "connected"
    connected_at: Optional[datetime] = None
    disconnected_at: Optional[datetime] = None
    last_error: Optional[str] = None
    capabilities_snapshot: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class MCPSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(default_factory=lambda: new_id("mcp_session"))
    server_id: str
    status: Literal["connected", "disconnected", "degraded"] = "connected"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MCPToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_id: Optional[str] = None
    tool_name: str
    run_id: str = "run_mcp_client"
    goal_id: str = "goal_mcp_client"
    arguments: Dict[str, Any] = Field(default_factory=dict)
    caller: str = "mcp_client"


class MCPToolCallResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_id: Optional[str] = None
    tool_invocation_id: Optional[str] = None
    approval_id: Optional[str] = None
    status: Literal["completed", "failed", "waiting_for_human"] = "completed"
    is_error: bool = False
    content: List[Dict[str, Any]] = Field(default_factory=list)
    structured_content: Dict[str, Any] = Field(default_factory=dict)
    audit_record_ids: List[str] = Field(default_factory=list)


class AgentCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol: Literal["a2a"] = "a2a"
    name: str = "Wenda OS"
    description: str
    version: str
    url: str = "/api"
    capabilities: List[str] = Field(default_factory=list)
    skills_endpoint: str = "/api/skills"
    security: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class A2ATaskCallback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    external_agent: str
    status: Literal["submitted", "running", "completed", "failed"]
    run_id: Optional[str] = None
    goal: Optional[str] = None
    message: str = ""
    artifacts: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class A2AAgentCardImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card: AgentCard
    source: str = "external"
    verification_secret: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


A2ATaskStatus = Literal["submitted", "running", "completed", "failed", "cancelled"]


class A2ATask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(default_factory=lambda: new_id("a2a_task"))
    external_agent: str
    goal: str = ""
    status: A2ATaskStatus = "submitted"
    run_id: Optional[str] = None
    verified: bool = False
    verification_method: Literal["none", "hmac_sha256"] = "none"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class A2ATaskEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(default_factory=lambda: new_id("a2a_event"))
    task_id: str
    event_type: str = "status"
    status: Optional[A2ATaskStatus] = None
    message: str = ""
    verified: bool = False
    verification_method: Literal["none", "hmac_sha256"] = "none"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class A2ACallbackVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verified: bool = False
    method: Literal["none", "hmac_sha256"] = "none"
    reason: str = ""
    signature_expected: Optional[str] = None


class ExternalFrameworkAdapterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str
    framework: str
    module_name: Optional[str] = None
    import_endpoint: str = ""
    supports_trace_import: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AdapterBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding_id: str = Field(default_factory=lambda: new_id("adapter_binding"))
    adapter_id: str
    framework: str
    module_name: Optional[str] = None
    importable: bool = False
    status: Literal["implemented", "degraded", "failed"] = "degraded"
    notes: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AdapterProbeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str
    framework: str
    available: bool = False
    status: Literal["implemented", "degraded", "failed"] = "degraded"
    importable_modules: List[str] = Field(default_factory=list)
    missing_modules: List[str] = Field(default_factory=list)
    message: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class MCPJsonRpcRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jsonrpc: Literal["2.0"] = "2.0"
    id: Optional[Any] = None
    method: str
    params: Dict[str, Any] = Field(default_factory=dict)
