from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state, get_tool_executor, get_trust_service
from backend.app.core.config import settings
from backend.app.schemas.approval import ApprovalRequest
from backend.app.schemas.compatibility import ExternalToolRegistration
from backend.app.schemas.tool import ToolCard, ToolInvocation, ToolInvokeRequest
from backend.app.schemas.trust import (
    SandboxCliRequest,
    SandboxExecutionResult,
    SandboxFilesystemRequest,
    SandboxOpenAPIValidateRequest,
    TrustAuditRecord,
)
from backend.app.tools.sandbox import ToolSandboxExecutor
from backend.app.trust.secret_redactor import SecretRedactor

router = APIRouter(prefix="/api/tools", tags=["tools"])


@router.get("", response_model=list[ToolCard])
async def list_tools() -> list[ToolCard]:
    return get_tool_executor(get_state()).list_specs(public_only=True)


@router.post("/invoke", response_model=ToolInvocation)
async def invoke_tool(request: ToolInvokeRequest) -> ToolInvocation:
    state = get_state()
    spec = state.tool_specs.get(request.tool_name)
    if not settings.phase1 and spec is not None and spec.permission_level == "restricted":
        redacted = SecretRedactor().redact(request.input)
        goal_id = str(redacted.get("goal_id", "unknown"))
        approval = ApprovalRequest(
            run_id=request.run_id,
            goal_id=goal_id,
            action_type="restricted_tool",
            action_ref=request.tool_name,
            reason="Public tool invocation requires human approval.",
            requested_by="public_api",
            metadata={"input": redacted},
        )
        state.add_approval(approval)
    executor = get_tool_executor(state)
    return executor.invoke_public(
        tool_name=request.tool_name,
        run_id=request.run_id,
        input_data=request.input,
    )


@router.post("/sandbox/filesystem", response_model=SandboxExecutionResult)
async def run_filesystem_sandbox(request: SandboxFilesystemRequest) -> SandboxExecutionResult:
    state = get_state()
    return ToolSandboxExecutor(state, get_trust_service(state)).run_filesystem(request)


@router.post("/sandbox/cli", response_model=SandboxExecutionResult)
async def run_cli_sandbox(request: SandboxCliRequest) -> SandboxExecutionResult:
    state = get_state()
    return ToolSandboxExecutor(state, get_trust_service(state)).run_cli(request)


@router.post("/sandbox/openapi/validate", response_model=SandboxExecutionResult)
async def validate_openapi_sandbox(request: SandboxOpenAPIValidateRequest) -> SandboxExecutionResult:
    state = get_state()
    return ToolSandboxExecutor(state, get_trust_service(state)).validate_openapi(request)


@router.get("/invocations/{tool_invocation_id}/audit", response_model=list[TrustAuditRecord])
async def get_tool_invocation_audit(tool_invocation_id: str) -> list[TrustAuditRecord]:
    state = get_state()
    if state.get_tool_invocation(tool_invocation_id) is None:
        raise HTTPException(status_code=404, detail="tool invocation not found")
    return state.list_trust_audits_for_tool_invocation(tool_invocation_id)


@router.post("/register-external", response_model=ToolCard)
async def register_external_tool(request: ExternalToolRegistration) -> ToolCard:
    if request.permission_level not in {"safe", "restricted"}:
        raise HTTPException(
            status_code=400,
            detail="external tools can only be registered as safe or restricted",
        )
    if request.permission_level == "restricted":
        requires_human_approval = True if request.requires_human_approval is None else request.requires_human_approval
        allowed_callers = request.allowed_callers or ["external_adapter"]
    else:
        requires_human_approval = False if request.requires_human_approval is None else request.requires_human_approval
        allowed_callers = request.allowed_callers or ["public_api", "external_adapter"]
    tool = ToolCard(
        name=request.name,
        description=request.description,
        capability=request.capability,
        input_schema=request.input_schema,
        output_schema=request.output_schema,
        permission_level=request.permission_level,
        requires_human_approval=requires_human_approval,
        side_effect=request.side_effect,
        allowed_callers=allowed_callers,
        protocol=request.protocol,
        status="implemented",
    )
    try:
        return get_state().register_tool_card(tool, replace=False)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="tool name already registered") from exc
