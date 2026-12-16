import hashlib
import hmac
import importlib.util
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.api.dependencies import get_state, get_tool_executor, get_trust_service
from backend.app.core.time import utc_now
from backend.app.schemas.approval import ApprovalRequest
from backend.app.schemas.compatibility import (
    A2AAgentCardImport,
    A2ACallbackVerification,
    A2ATask,
    A2ATaskCallback,
    A2ATaskEvent,
    AdapterBinding,
    AdapterImportResult,
    AdapterProbeResult,
    AgentCard,
    CompatibilityAdapter,
    CompatibilityHealthResult,
    ExternalRunImport,
    MCPPromptDescriptor,
    MCPResourceDescriptor,
    MCPJsonRpcRequest,
    MCPServerConnection,
    MCPServerRegistration,
    MCPSession,
    MCPToolCallRequest,
    MCPToolCallResult,
    MCPToolDescriptor,
)
from backend.app.schemas.context import ContextBudget, ContextPacket, ContextPlan, ContextSource, ContextTrace
from backend.app.schemas.evaluation import EvaluationResult
from backend.app.schemas.operations import A2ATaskAuditReport, MCPConformanceReport, ProtocolCompatibilitySummary
from backend.app.schemas.rag import Citation, RagDebugTrace
from backend.app.schemas.record import Record, RecordCreateRequest, RecordType, SourceRef
from backend.app.schemas.run import LoopRun
from backend.app.schemas.tool import ToolInvocation
from backend.app.schemas.trust import TrustCheckRequest
from backend.app.schemas.world import Claim, Evidence

router = APIRouter(prefix="/api/compatibility", tags=["compatibility"])


@router.get("/protocols/summary", response_model=ProtocolCompatibilitySummary)
async def get_protocol_summary() -> ProtocolCompatibilitySummary:
    state = get_state()
    adapters = state.compatibility_adapters
    return ProtocolCompatibilitySummary(
        status="implemented",
        mcp={
            "status": "implemented",
            "server_count": len(state.mcp_servers),
            "connected_server_count": sum(1 for item in state.mcp_servers.values() if item.status == "connected"),
            "jsonrpc_methods": ["initialize", "resources/list", "resources/read", "tools/list", "tools/call", "prompts/list", "prompts/get"],
            "remote_execution_enabled": False,
            "public_discovery_policy": "safe_only",
        },
        a2a={
            "status": "implemented",
            "imported_agent_cards": len(state.a2a_agent_cards),
            "task_count": len(state.a2a_tasks),
            "event_count": sum(len(items) for items in state.a2a_task_events_by_task.values()),
            "callback_verification": "local_hmac_metadata",
            "federation_enabled": False,
        },
        adapters={
            "registered": len(adapters),
            "bindings": len(state.adapter_bindings),
            "optional_sdks_required": False,
            "implemented": [item.adapter_id for item in adapters if item.status == "implemented"],
            "placeholder": [item.adapter_id for item in adapters if item.status == "placeholder"],
        },
        boundaries={
            "plugin_market": False,
            "remote_mcp_execution": False,
            "full_a2a_federation": False,
            "sdk_runtime_execution": False,
        },
    )


@router.get("/adapters", response_model=list[CompatibilityAdapter])
async def list_compatibility_adapters() -> list[CompatibilityAdapter]:
    return get_state().compatibility_adapters


@router.get("/adapters/{adapter_id}/health", response_model=CompatibilityHealthResult)
async def get_adapter_health(adapter_id: str) -> CompatibilityHealthResult:
    adapter = _find_adapter(adapter_id)
    if adapter is None:
        return CompatibilityHealthResult(
            adapter_id=adapter_id,
            status="failed",
            can_execute=False,
            checks={"registered": False},
            message="adapter is not registered",
        )
    status = "implemented" if adapter.status == "implemented" and adapter.can_execute else "degraded"
    return CompatibilityHealthResult(
        adapter_id=adapter.adapter_id,
        status=status,
        can_execute=adapter.can_execute,
        checks={
            "registered": True,
            "protocol": adapter.protocol,
            "kind": adapter.kind,
            "capability_status": adapter.status,
        },
        message=adapter.notes or "adapter is available",
    )


@router.get("/adapters/{adapter_id}/binding", response_model=AdapterBinding)
async def get_adapter_binding(adapter_id: str) -> AdapterBinding:
    state = get_state()
    binding = state.get_adapter_binding(adapter_id)
    if binding is None:
        binding = _create_adapter_binding(adapter_id)
        state.add_adapter_binding(binding)
    return binding


@router.post("/adapters/{adapter_id}/probe", response_model=AdapterProbeResult)
async def probe_adapter_binding(adapter_id: str) -> AdapterProbeResult:
    result, binding = _probe_adapter(adapter_id)
    get_state().add_adapter_binding(binding)
    return result


@router.get("/mcp/capabilities")
async def get_mcp_capabilities() -> dict:
    return {
        "protocol": "mcp",
        "transport": "jsonrpc_http",
        "version": "phase3-minimal",
        "capabilities": {
            "resources": True,
            "tools": True,
            "prompts": True,
            "safe_tool_call": True,
            "restricted_tool_call": False,
            "dangerous_tool_call": False,
        },
        "policy": {
            "public_tool_policy": "safe_only",
            "restricted_tools": "internal_or_adapter_only",
            "dangerous_tools": "blocked",
        },
    }


@router.post("/mcp/servers", response_model=MCPServerRegistration)
async def register_mcp_server(request: MCPServerRegistration) -> MCPServerRegistration:
    server = request.model_copy(update={"status": request.status or "registered", "updated_at": utc_now()})
    return get_state().add_mcp_server(server)


@router.get("/mcp/servers", response_model=list[MCPServerRegistration])
async def list_mcp_servers() -> list[MCPServerRegistration]:
    return get_state().list_mcp_servers()


@router.post("/mcp/servers/{server_id}/connect", response_model=MCPServerConnection)
async def connect_mcp_server(server_id: str) -> MCPServerConnection:
    state = get_state()
    server = state.get_mcp_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="mcp server not found")
    capabilities = _mcp_server_capabilities(server)
    server = server.model_copy(
        update={
            "status": "connected",
            "capabilities_snapshot": capabilities,
            "updated_at": utc_now(),
        }
    )
    state.add_mcp_server(server)
    session = MCPSession(server_id=server.server_id, status="connected", metadata={"transport": server.transport})
    state.add_mcp_session(session)
    return MCPServerConnection(
        server_id=server.server_id,
        status="connected",
        connected_at=utc_now(),
        capabilities_snapshot=capabilities,
        metadata={"session_id": session.session_id},
    )


@router.post("/mcp/servers/{server_id}/disconnect", response_model=MCPServerConnection)
async def disconnect_mcp_server(server_id: str) -> MCPServerConnection:
    state = get_state()
    server = state.get_mcp_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="mcp server not found")
    server = server.model_copy(update={"status": "registered", "updated_at": utc_now()})
    state.add_mcp_server(server)
    for session in state.list_mcp_sessions(server_id):
        state.add_mcp_session(session.model_copy(update={"status": "disconnected", "updated_at": utc_now()}))
    return MCPServerConnection(
        server_id=server.server_id,
        status="registered",
        disconnected_at=utc_now(),
        capabilities_snapshot=server.capabilities_snapshot,
    )


@router.get("/mcp/servers/{server_id}/capabilities")
async def get_mcp_server_capabilities(server_id: str) -> dict:
    server = get_state().get_mcp_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="mcp server not found")
    return _mcp_server_capabilities(server)


@router.post("/mcp/servers/{server_id}/probe")
async def probe_mcp_server(server_id: str) -> dict:
    state = get_state()
    server = state.get_mcp_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="mcp server not found")
    result = {
        "server_id": server.server_id,
        "status": "implemented" if server.transport in {"local", "http", "sse", "stdio"} else "degraded",
        "network_executed": False,
        "validate_only": True,
        "checks": {
            "has_name": bool(server.name),
            "transport": server.transport,
            "resources": len(server.resources),
            "prompts": len(server.prompts),
            "tools": len(server.tools),
            "remote_execution_enabled": False,
        },
    }
    state.add_mcp_server(server.model_copy(update={"last_probe_result": result, "updated_at": utc_now()}))
    return result


@router.get("/mcp/servers/{server_id}/conformance", response_model=MCPConformanceReport)
async def get_mcp_server_conformance(server_id: str) -> MCPConformanceReport:
    server = get_state().get_mcp_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="mcp server not found")
    public_tools = _mcp_tools()
    checks = {
        "registered": True,
        "connected": server.status == "connected",
        "has_capabilities_snapshot": bool(server.capabilities_snapshot),
        "public_discovery_safe_only": all(item.get("permission_level") == "safe" for item in public_tools),
        "remote_execution_disabled": True,
        "restricted_requires_approval": True,
        "dangerous_blocked": True,
    }
    warnings: List[str] = []
    if not checks["connected"]:
        warnings.append("server is not connected")
    if not checks["has_capabilities_snapshot"]:
        warnings.append("capabilities snapshot is empty; connect or probe the server")
    return MCPConformanceReport(
        server_id=server.server_id,
        passed=all(checks.values()),
        status=server.status,
        checks=checks,
        warnings=warnings,
    )


@router.get("/mcp/servers/{server_id}", response_model=MCPServerRegistration)
async def get_mcp_server(server_id: str) -> MCPServerRegistration:
    server = get_state().get_mcp_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="mcp server not found")
    return server


@router.post("/mcp/client/tools/call", response_model=MCPToolCallResult)
async def call_mcp_client_tool(request: MCPToolCallRequest) -> MCPToolCallResult:
    return _call_mcp_tool(request)


@router.post("/mcp/jsonrpc")
async def handle_mcp_jsonrpc(request: MCPJsonRpcRequest) -> dict:
    method = request.method
    if method == "initialize":
        return _jsonrpc_result(request.id, await get_mcp_capabilities())
    if method == "resources/list":
        return _jsonrpc_result(request.id, {"resources": _mcp_resources()})
    if method == "resources/read":
        uri = str(request.params.get("uri", ""))
        return _jsonrpc_result(request.id, _mcp_read_resource(uri, request.params))
    if method == "tools/list":
        return _jsonrpc_result(request.id, {"tools": _mcp_tools()})
    if method == "prompts/list":
        return _jsonrpc_result(request.id, {"prompts": _mcp_prompts()})
    if method == "prompts/get":
        name = str(request.params.get("name", ""))
        return _jsonrpc_result(request.id, _mcp_get_prompt(name, request.params))
    if method == "tools/call":
        tool_name = str(request.params.get("name", ""))
        arguments = dict(request.params.get("arguments", {}))
        run_id = str(arguments.pop("run_id", request.params.get("run_id", "run_mcp_jsonrpc")))
        goal_id = str(arguments.get("goal_id", request.params.get("goal_id", "goal_mcp_jsonrpc")))
        arguments["goal_id"] = goal_id
        result = _call_mcp_tool(MCPToolCallRequest(tool_name=tool_name, run_id=run_id, goal_id=goal_id, arguments=arguments))
        return _jsonrpc_result(
            request.id,
            {
                "isError": result.is_error,
                "content": result.content,
                "structuredContent": result.structured_content,
            },
        )
    return _jsonrpc_error(request.id, -32601, "method not found: %s" % method)


@router.get("/mcp/resources")
async def list_mcp_resources() -> dict:
    return {
        "protocol": "mcp",
        "transport": "local_http",
        "resources": _mcp_resources(),
    }


@router.get("/mcp/tools")
async def list_mcp_tools() -> dict:
    return {
        "protocol": "mcp",
        "transport": "local_http",
        "tools": _mcp_tools(),
    }


@router.get("/mcp/prompts")
async def list_mcp_prompts() -> dict:
    return {
        "protocol": "mcp",
        "transport": "local_http",
        "prompts": _mcp_prompts(),
    }


@router.post("/mcp/tools/{tool_name}/call", response_model=ToolInvocation)
async def call_mcp_tool(tool_name: str, payload: dict) -> ToolInvocation:
    run_id = str(payload.get("run_id", "run_mcp_local"))
    input_data = dict(payload.get("input", {}))
    if "goal_id" not in input_data:
        input_data["goal_id"] = str(payload.get("goal_id", "goal_mcp_local"))
    return get_tool_executor(get_state()).invoke(tool_name, run_id, input_data)


@router.get("/a2a/agent-card", response_model=AgentCard)
async def get_a2a_agent_card() -> AgentCard:
    state = get_state()
    return AgentCard(
        description="Local-first Agent OS for private knowledge, records, context, tools, evidence graphs, and compatibility adapters.",
        version=state.kernel.manifest().version,
        capabilities=[
            "goal_loop_run",
            "world_graph_query",
            "evidence_graph_query",
            "record_graph_query",
            "safe_tool_invocation",
            "mcp_jsonrpc_minimal",
            "external_run_import",
            "skill_draft_generation",
        ],
        security={
            "local_first": True,
            "public_tool_policy": "safe_only",
            "restricted_tools": "not_exposed_publicly",
            "dangerous_tools": "blocked",
        },
    )


@router.get("/a2a/status")
async def get_a2a_status() -> dict:
    return {
        "protocol": "a2a",
        "status": "ready",
        "agent_card": "/api/compatibility/a2a/agent-card",
    }


@router.post("/a2a/agent-cards/import", response_model=A2AAgentCardImport)
async def import_a2a_agent_card(request: A2AAgentCardImport) -> A2AAgentCardImport:
    return get_state().add_a2a_agent_card(request)


@router.get("/a2a/agent-cards", response_model=list[A2AAgentCardImport])
async def list_a2a_agent_cards() -> list[A2AAgentCardImport]:
    return get_state().list_a2a_agent_cards()


@router.post("/a2a/tasks", response_model=A2ATask)
async def create_a2a_task(request: A2ATask) -> A2ATask:
    return get_state().add_a2a_task(request)


@router.get("/a2a/tasks", response_model=list[A2ATask])
async def list_a2a_tasks() -> list[A2ATask]:
    return get_state().list_a2a_tasks()


@router.get("/a2a/tasks/{task_id}", response_model=A2ATask)
async def get_a2a_task(task_id: str) -> A2ATask:
    task = get_state().get_a2a_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="a2a task not found")
    return task


@router.post("/a2a/tasks/{task_id}/events", response_model=A2ATaskEvent)
async def append_a2a_task_event(task_id: str, request: A2ATaskEvent) -> A2ATaskEvent:
    state = get_state()
    task = state.get_a2a_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="a2a task not found")
    event = request.model_copy(update={"task_id": task_id})
    state.add_a2a_task_event(event)
    if event.status:
        state.add_a2a_task(task.model_copy(update={"status": event.status, "updated_at": utc_now()}))
    return event


@router.get("/a2a/tasks/{task_id}/events", response_model=list[A2ATaskEvent])
async def list_a2a_task_events(task_id: str) -> list[A2ATaskEvent]:
    if get_state().get_a2a_task(task_id) is None:
        raise HTTPException(status_code=404, detail="a2a task not found")
    return get_state().list_a2a_task_events(task_id)


@router.get("/a2a/tasks/{task_id}/audit", response_model=A2ATaskAuditReport)
async def get_a2a_task_audit(task_id: str) -> A2ATaskAuditReport:
    state = get_state()
    task = state.get_a2a_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="a2a task not found")
    events = state.list_a2a_task_events(task_id)
    records = []
    if task.run_id:
        records = [
            item.model_dump(mode="json")
            for item in state.record_store.list_by_run(task.run_id)
            if item.content.get("task_id") == task_id or item.content.get("a2a_event_id") in {event.event_id for event in events}
        ]
    task_entity = state.world_store.get_entity_by_external("a2a_task", task_id)
    entities = state.world_store.list_entities(external_id=task_id)
    relations = []
    if task_entity is not None:
        relations = [
            relation.model_dump(mode="json")
            for relation in state.world_store.list_relations()
            if relation.source_entity_id == task_entity.entity_id or relation.target_entity_id == task_entity.entity_id
        ]
    verification = {
        "task_verified": task.verified,
        "task_verification_method": task.verification_method,
        "verified_events": sum(1 for event in events if event.verified),
        "unverified_events": sum(1 for event in events if not event.verified),
        "failed_callback_recorded": any(item.get("record_type") == "failure" for item in records),
    }
    return A2ATaskAuditReport(
        task_id=task_id,
        task=task.model_dump(mode="json"),
        events=[event.model_dump(mode="json") for event in events],
        records=records,
        world_entities=[entity.model_dump(mode="json") for entity in entities],
        world_relations=relations,
        verification=verification,
    )


@router.post("/a2a/tasks/callback")
async def receive_a2a_task_callback(callback: A2ATaskCallback) -> dict:
    state = get_state()
    verification = _verify_a2a_callback(callback)
    existing_task = state.get_a2a_task(callback.task_id)
    if existing_task is None:
        task = A2ATask(
            task_id=callback.task_id,
            external_agent=callback.external_agent,
            goal=callback.goal or "",
            status=callback.status,
            run_id=callback.run_id,
            verified=verification.verified,
            verification_method=verification.method,
            metadata={"callback_metadata": callback.metadata},
        )
    else:
        task = existing_task.model_copy(
            update={
                "status": callback.status,
                "run_id": callback.run_id or existing_task.run_id,
                "verified": existing_task.verified or verification.verified,
                "verification_method": verification.method if verification.verified else existing_task.verification_method,
                "updated_at": utc_now(),
            }
        )
    state.add_a2a_task(task)
    event = A2ATaskEvent(
        task_id=callback.task_id,
        event_type="callback",
        status=callback.status,
        message=callback.message,
        verified=verification.verified,
        verification_method=verification.method,
        metadata={"verification": verification.model_dump(mode="json"), "artifacts": callback.artifacts},
    )
    state.add_a2a_task_event(event)
    run = state.get_run(callback.run_id) if callback.run_id else None
    if run is None:
        raw_goal = callback.goal or "External A2A task callback: %s" % callback.task_id
        goal = GoalCompiler().compile(raw_goal, [])
        goal.metadata.update({"source": "a2a_callback", "task_id": callback.task_id})
        state.add_goal(goal)
        run = LoopRun(
            goal_id=goal.goal_id,
            status="failed" if callback.status == "failed" else "completed",
            current_phase="decide",
            iteration=1,
            final_answer=callback.message or "A2A callback received.",
            metadata={"source": "a2a_callback", "task_id": callback.task_id, "external_agent": callback.external_agent},
        )
        state.add_run(run)
    elif callback.run_id and task.run_id != callback.run_id:
        state.add_a2a_task(task.model_copy(update={"run_id": callback.run_id, "updated_at": utc_now()}))
    goal_id = run.goal_id
    agent_entity = state.world_store.register_entity(
        "agent",
        callback.external_agent,
        callback.external_agent,
        state=callback.status,
        metadata={"protocol": "a2a", "task_id": callback.task_id},
    )
    record_type: RecordType = "failure" if callback.status == "failed" else "decision"
    record = state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=goal_id,
            record_type=record_type,
            phase="external",
            created_by="agent",
            visibility="internal",
            content={
                **callback.model_dump(mode="json"),
                "verification": verification.model_dump(mode="json"),
                "a2a_event_id": event.event_id,
            },
        )
    )
    record_entity = state.world_store.get_entity_by_external("record", record.record_id)
    if record_entity is not None:
        state.world_store.add_relation("produces_record", agent_entity.entity_id, record_entity.entity_id)
    task_entity = state.world_store.get_entity_by_external("a2a_task", callback.task_id)
    if task_entity is not None and record_entity is not None:
        state.world_store.add_relation("produces_record", task_entity.entity_id, record_entity.entity_id)
    snapshot = state.world_store.create_snapshot(run.run_id, goal_id=goal_id, summary="A2A callback imported.")
    state.add_world_snapshot(snapshot)
    return {
        "status": "accepted",
        "run_id": run.run_id,
        "goal_id": goal_id,
        "record_id": record.record_id,
        "world_snapshot_id": snapshot.snapshot_id,
        "verification": verification.model_dump(mode="json"),
        "a2a_event_id": event.event_id,
    }


@router.post("/adapters/openai-agents/import-trace", response_model=AdapterImportResult)
async def import_openai_agents_trace(request: ExternalRunImport) -> AdapterImportResult:
    return _import_external_run("openai-agents", request)


@router.post("/adapters/langgraph/import-run", response_model=AdapterImportResult)
async def import_langgraph_run(request: ExternalRunImport) -> AdapterImportResult:
    return _import_external_run("langgraph", request)


@router.post("/adapters/generic/import-run", response_model=AdapterImportResult)
async def import_generic_external_run(request: ExternalRunImport) -> AdapterImportResult:
    return _import_external_run(request.adapter_id or "generic-external-run", request)


def _import_external_run(adapter_id: str, request: ExternalRunImport) -> AdapterImportResult:
    state = get_state()
    errors: List[str] = []
    if not request.events:
        errors.append("external import has no trace events")
    if request.status == "failed":
        errors.append("external run status is failed")

    adapter = _ensure_adapter_entity(adapter_id)
    goal = GoalCompiler().compile(request.goal, request.knowledge_base_ids)
    goal.metadata.update(
        {
            "source": "external_adapter",
            "adapter_id": adapter_id,
            "external_run_id": request.external_run_id,
            "external_goal_id": request.external_goal_id,
        }
    )
    state.add_goal(goal)

    run_status = "failed" if errors else request.status
    if run_status not in {"running", "completed", "failed"}:
        run_status = "completed"
    final_answer = request.final_answer or (
        "External run import failed: %s" % "; ".join(errors)
        if run_status == "failed"
        else "External run imported into Wenda OS."
    )
    run = LoopRun(
        goal_id=goal.goal_id,
        status=run_status,  # type: ignore[arg-type]
        current_phase="decide",
        iteration=max(1, len(request.events)),
        final_answer=final_answer,
        failure_reason="; ".join(errors) if errors else None,
        metadata={
            "source": "external_adapter",
            "adapter_id": adapter_id,
            "external_run_id": request.external_run_id,
            **request.metadata,
        },
    )
    state.add_run(run)
    if adapter is not None:
        run_entity = state.world_store.get_entity_by_external("run", run.run_id)
        if run_entity is not None:
            state.world_store.add_relation("targets", adapter.entity_id, run_entity.entity_id)

    record_ids: List[str] = []
    tool_record_ids: List[str] = []
    model_record_ids: List[str] = []
    claim_ids: List[str] = []
    evidence_ids: List[str] = []
    citations: List[Citation] = []
    unauthorized_tools: List[str] = []

    for event in request.events:
        record_supports: List[str] = []
        source_refs = event.source_refs
        if event.event_type == "evidence" or event.claim or event.evidence:
            claim_text = event.claim or str(event.content.get("claim", "")) or final_answer
            claim = Claim(
                run_id=run.run_id,
                goal_id=goal.goal_id,
                claim_type="answer",
                text=claim_text,
                status="supported" if source_refs or event.evidence else "unverified",
                confidence=event.evidence.get("confidence"),
            )
            state.world_store.add_claim(claim)
            claim_ids.append(claim.claim_id)
            evidence = Evidence(
                evidence_type=str(event.evidence.get("evidence_type", "citation")),  # type: ignore[arg-type]
                run_id=run.run_id,
                goal_id=goal.goal_id,
                claim_id=claim.claim_id,
                source_chunk_id=source_refs[0].chunk_id if source_refs else event.evidence.get("source_chunk_id"),
                source_ref=_source_ref_text(source_refs, event.evidence),
                quote=event.evidence.get("quote"),
                relevance_score=event.evidence.get("relevance_score"),
                grounding_score=event.evidence.get("grounding_score"),
                metadata={"external_event_id": event.event_id, **event.metadata},
                content=event.evidence or event.content,
                source_refs=source_refs,
                confidence=float(event.evidence.get("confidence", 0.8 if source_refs else 0.0)),
            )
            state.world_store.add_evidence(evidence)
            evidence_ids.append(evidence.evidence_id)
            record_supports.append(evidence.evidence_id)
            _link_claim_evidence(claim, evidence)
            citation = _citation_from_source_ref(source_refs[0]) if source_refs else None
            if citation is not None:
                citations.append(citation)

        record_type = _record_type_for_event(event.event_type)
        record = state.add_record(
            RecordCreateRequest(
                run_id=run.run_id,
                goal_id=goal.goal_id,
                record_type=record_type,
                phase=event.phase,
                created_by=_creator_for_event(event),
                visibility="internal",
                content={
                    "external_event_id": event.event_id,
                    "adapter_id": adapter_id,
                    "event_type": event.event_type,
                    "tool_name": event.tool_name,
                    "model": event.model,
                    "status": event.status,
                    "input": event.input,
                    "output": event.output,
                    "content": event.content,
                    "metadata": event.metadata,
                },
                source_refs=source_refs,
                supports=record_supports,
            )
        )
        record_ids.append(record.record_id)
        if record_type == "tool_invocation":
            tool_record_ids.append(record.record_id)
            unauthorized_tools.extend(_register_external_tool_invocation(event, run.run_id, record))
        if record_type == "model_invocation":
            model_record_ids.append(record.record_id)
            _register_external_model_event(event, record)

    if errors:
        failure_record = state.add_record(
            RecordCreateRequest(
                run_id=run.run_id,
                goal_id=goal.goal_id,
                record_type="failure",
                phase="external",
                created_by="system",
                visibility="internal",
                content={"adapter_id": adapter_id, "errors": errors, "external_run_id": request.external_run_id},
            )
        )
        record_ids.append(failure_record.record_id)

    decision_record = state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=goal.goal_id,
            record_type="decision",
            phase="decide",
            created_by="system",
            visibility="internal",
            content={
                "adapter_id": adapter_id,
                "external_run_id": request.external_run_id,
                "import_status": "failed" if errors else "completed",
                "record_count": len(record_ids),
                "claim_count": len(claim_ids),
                "evidence_count": len(evidence_ids),
            },
        )
    )
    record_ids.append(decision_record.record_id)

    eval_result = _evaluate_external_import(
        has_trace=bool(request.events),
        has_records=bool(record_ids),
        has_evidence=bool(evidence_ids),
        unauthorized_tools=unauthorized_tools,
        errors=errors,
    )
    verification_record = state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=goal.goal_id,
            record_type="verification",
            phase="verify",
            created_by="system",
            visibility="internal",
            content={
                "eval_case_id": "eval_external_compatibility_minimum",
                "eval_result": eval_result.model_dump(mode="json"),
            },
        )
    )
    record_ids.append(verification_record.record_id)

    context_packet = _create_external_context_packet(
        run_id=run.run_id,
        goal_id=goal.goal_id,
        records=[state.record_store.get(record_id) for record_id in record_ids],
        claim_ids=claim_ids,
        evidence_ids=evidence_ids,
    )
    state.add_context_packet(context_packet)

    snapshot = state.world_store.create_snapshot(
        run.run_id,
        goal_id=goal.goal_id,
        summary="External adapter import via %s." % adapter_id,
    )
    state.add_world_snapshot(snapshot)

    trace = RagDebugTrace(
        run_id=run.run_id,
        raw_query=request.goal,
        final_context=context_packet.final_context,
        draft_answer=request.final_answer or "",
        final_answer=final_answer,
        citations=citations,
        context_packet_id=context_packet.context_packet_id,
        world_snapshot_id=snapshot.snapshot_id,
        eval_case_id="eval_external_compatibility_minimum",
        metadata={
            "adapter_id": adapter_id,
            "external_run_id": request.external_run_id,
            "event_count": len(request.events),
            "record_ids": record_ids,
            "claim_ids": claim_ids,
            "evidence_ids": evidence_ids,
            "unauthorized_tools": unauthorized_tools,
        },
    )
    state.add_trace(trace)
    state.add_run(run)

    return AdapterImportResult(
        adapter_id=adapter_id,
        status="failed" if errors else "completed",
        run_id=run.run_id,
        goal_id=goal.goal_id,
        record_ids=record_ids,
        tool_invocation_record_ids=tool_record_ids,
        model_invocation_record_ids=model_record_ids,
        claim_ids=claim_ids,
        evidence_ids=evidence_ids,
        world_snapshot_id=snapshot.snapshot_id,
        trace_id=trace.trace_id,
        eval_result=eval_result,
        errors=errors,
    )


def _call_mcp_tool(request: MCPToolCallRequest) -> MCPToolCallResult:
    state = get_state()
    server = state.get_mcp_server(request.server_id) if request.server_id else None
    descriptor = _find_mcp_tool_descriptor(server, request.tool_name)
    spec = state.tool_specs.get(request.tool_name)
    permission_level = (
        getattr(spec, "permission_level", None)
        or (descriptor.permission_level if descriptor else None)
        or "restricted"
    )
    arguments = dict(request.arguments)
    arguments.setdefault("goal_id", request.goal_id)

    approval_id: Optional[str] = None
    if permission_level in {"restricted", "internal"}:
        approval = ApprovalRequest(
            run_id=request.run_id,
            goal_id=request.goal_id,
            action_type="mcp_tool_call",
            action_ref=request.tool_name,
            reason="MCP tool call requires human approval.",
            requested_by="mcp_client",
            metadata={
                "server_id": request.server_id,
                "arguments": arguments,
                "permission_level": permission_level,
            },
        )
        state.add_approval(approval)
        approval_id = approval.approval_id

    if spec is not None:
        invocation = get_tool_executor(state).invoke(request.tool_name, request.run_id, arguments)
        audits = state.list_trust_audits_for_tool_invocation(invocation.tool_invocation_id)
        status = "waiting_for_human" if approval_id else ("completed" if invocation.status == "completed" else "failed")
        return MCPToolCallResult(
            server_id=request.server_id,
            tool_invocation_id=invocation.tool_invocation_id,
            approval_id=approval_id,
            status=status,
            is_error=invocation.status == "failed",
            content=[{"type": "text", "text": invocation.error or status}],
            structured_content=invocation.model_dump(mode="json"),
            audit_record_ids=[item.audit_record_id for item in audits],
        )

    invocation = ToolInvocation(
        tool_name=request.tool_name,
        run_id=request.run_id,
        caller="mcp_client",
        input=arguments,
        status="pending" if approval_id else "running",
    )
    state.add_tool_invocation(invocation)
    trust = get_trust_service(state).check(
        TrustCheckRequest(
            actor="public_api",
            action="mcp.tools.call",
            resource="tool:%s" % request.tool_name,
            tool_name=request.tool_name,
            permission_level=permission_level,
            run_id=request.run_id,
            goal_id=request.goal_id,
            input=arguments,
        ),
        tool_invocation_id=invocation.tool_invocation_id,
    )
    if permission_level == "dangerous" or trust.blocked_reason:
        invocation = invocation.model_copy(update={"status": "failed", "error": trust.blocked_reason or "dangerous tool is blocked"})
    elif approval_id:
        invocation = invocation.model_copy(update={"status": "pending", "error": "waiting for human approval"})
    else:
        invocation = invocation.model_copy(
            update={
                "status": "completed",
                "output": {
                    "validate_only": True,
                    "network_executed": False,
                    "message": "Remote MCP execution is disabled by default in Phase 11.",
                },
            }
        )
    state.add_tool_invocation(invocation)
    record = state.add_record(
        RecordCreateRequest(
            run_id=request.run_id,
            goal_id=request.goal_id,
            record_type="tool_invocation",
            phase="act",
            created_by="tool",
            visibility="internal",
            content={
                "protocol": "mcp",
                "server_id": request.server_id,
                "tool_invocation": invocation.model_dump(mode="json"),
            },
        )
    )
    invocation_entity = state.world_store.get_entity_by_external("tool_invocation", invocation.tool_invocation_id)
    record_entity = state.world_store.get_entity_by_external("record", record.record_id)
    if invocation_entity is not None and record_entity is not None:
        state.world_store.add_relation("produces_record", invocation_entity.entity_id, record_entity.entity_id)
    audits = state.list_trust_audits_for_tool_invocation(invocation.tool_invocation_id)
    return MCPToolCallResult(
        server_id=request.server_id,
        tool_invocation_id=invocation.tool_invocation_id,
        approval_id=approval_id,
        status="waiting_for_human" if approval_id else ("completed" if invocation.status == "completed" else "failed"),
        is_error=invocation.status == "failed" and approval_id is None,
        content=[{"type": "text", "text": invocation.error or invocation.output.get("message", invocation.status)}],
        structured_content=invocation.model_dump(mode="json"),
        audit_record_ids=[item.audit_record_id for item in audits],
    )


def _find_mcp_tool_descriptor(server: Optional[MCPServerRegistration], tool_name: str) -> Optional[MCPToolDescriptor]:
    if server is None:
        return None
    for descriptor in server.tools:
        if descriptor.name == tool_name:
            return descriptor
    return None


def _mcp_server_capabilities(server: MCPServerRegistration) -> dict:
    return {
        "server_id": server.server_id,
        "status": server.status,
        "transport": server.transport,
        "validate_only": True,
        "resources": [item.model_dump(mode="json") for item in (server.resources or _local_mcp_resource_descriptors())],
        "prompts": [item.model_dump(mode="json") for item in (server.prompts or _local_mcp_prompt_descriptors())],
        "tools": [item.model_dump(mode="json") for item in server.tools],
        "policy": {
            "remote_tools_default": server.tool_policy,
            "dangerous": "blocked",
            "restricted": "approval_required",
        },
    }


def _verify_a2a_callback(callback: A2ATaskCallback) -> A2ACallbackVerification:
    signature = str(callback.metadata.get("signature", ""))
    secret = _a2a_secret_for_agent(callback.external_agent)
    if not secret:
        return A2ACallbackVerification(verified=False, method="none", reason="no shared secret configured")
    payload = "%s:%s:%s:%s" % (callback.task_id, callback.external_agent, callback.status, callback.message)
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not signature:
        return A2ACallbackVerification(verified=False, method="hmac_sha256", reason="signature missing", signature_expected=expected)
    verified = hmac.compare_digest(signature, expected)
    return A2ACallbackVerification(
        verified=verified,
        method="hmac_sha256",
        reason="verified" if verified else "signature mismatch",
        signature_expected=expected,
    )


def _a2a_secret_for_agent(external_agent: str) -> Optional[str]:
    for imported_card in get_state().list_a2a_agent_cards():
        if imported_card.card.name == external_agent and imported_card.verification_secret:
            return imported_card.verification_secret
    return None


def _create_adapter_binding(adapter_id: str) -> AdapterBinding:
    result, binding = _probe_adapter(adapter_id)
    return binding


def _probe_adapter(adapter_id: str) -> tuple[AdapterProbeResult, AdapterBinding]:
    spec = _adapter_probe_spec(adapter_id)
    available_modules = [module for module in spec["modules"] if importlib.util.find_spec(module) is not None]
    missing_modules = [module for module in spec["modules"] if module not in available_modules]
    if spec["always_available"]:
        status = "implemented"
        available = True
        message = "protocol-equivalent import adapter is implemented"
    elif available_modules:
        status = "implemented"
        available = True
        message = "optional SDK is importable"
    else:
        status = "degraded"
        available = False
        message = "optional SDK is not installed; protocol-equivalent import remains available"
    result = AdapterProbeResult(
        adapter_id=adapter_id,
        framework=spec["framework"],
        available=available,
        status=status,
        importable_modules=available_modules,
        missing_modules=missing_modules,
        message=message,
        metadata={"optional_sdk_required": False, "import_endpoint": spec["import_endpoint"]},
    )
    binding = AdapterBinding(
        adapter_id=adapter_id,
        framework=spec["framework"],
        module_name=available_modules[0] if available_modules else (spec["modules"][0] if spec["modules"] else None),
        importable=available,
        status=status,
        notes=message,
        metadata=result.model_dump(mode="json"),
    )
    return result, binding


def _adapter_probe_spec(adapter_id: str) -> dict:
    specs = {
        "openai-agents": {
            "framework": "OpenAI Agents SDK",
            "modules": ["agents", "openai_agents"],
            "import_endpoint": "/api/compatibility/adapters/openai-agents/import-trace",
            "always_available": False,
        },
        "langgraph": {
            "framework": "LangGraph",
            "modules": ["langgraph"],
            "import_endpoint": "/api/compatibility/adapters/langgraph/import-run",
            "always_available": False,
        },
        "llamaindex": {
            "framework": "LlamaIndex",
            "modules": ["llama_index"],
            "import_endpoint": "/api/compatibility/adapters/generic/import-run",
            "always_available": False,
        },
        "autogen": {
            "framework": "AutoGen",
            "modules": ["autogen"],
            "import_endpoint": "/api/compatibility/adapters/generic/import-run",
            "always_available": False,
        },
        "crewai": {
            "framework": "CrewAI",
            "modules": ["crewai"],
            "import_endpoint": "/api/compatibility/adapters/generic/import-run",
            "always_available": False,
        },
        "generic-external-run": {
            "framework": "Generic External Run",
            "modules": [],
            "import_endpoint": "/api/compatibility/adapters/generic/import-run",
            "always_available": True,
        },
    }
    return specs.get(
        adapter_id,
        {
            "framework": adapter_id,
            "modules": [adapter_id.replace("-", "_")],
            "import_endpoint": "/api/compatibility/adapters/generic/import-run",
            "always_available": False,
        },
    )


def _mcp_resources() -> List[Dict[str, Any]]:
    return [item.model_dump(mode="json") for item in _local_mcp_resource_descriptors()]


def _mcp_tools() -> List[Dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.input_schema,
            "output_schema": tool.output_schema,
            "permission_level": tool.permission_level,
        }
        for tool in get_tool_executor(get_state()).list_specs(public_only=True)
    ]


def _mcp_prompts() -> List[Dict[str, Any]]:
    return [item.model_dump(mode="json") for item in _local_mcp_prompt_descriptors()]


def _local_mcp_resource_descriptors() -> List[MCPResourceDescriptor]:
    return [
        MCPResourceDescriptor(
            uri="wenda://world/entities",
            name="World Entities",
            description="Queryable Wenda OS world model entities.",
            mime_type="application/json",
        ),
        MCPResourceDescriptor(
            uri="wenda://world/relations",
            name="World Relations",
            description="Queryable Wenda OS world graph relations.",
            mime_type="application/json",
        ),
        MCPResourceDescriptor(
            uri="wenda://evidence/runs/{run_id}",
            name="Run Evidence Graph",
            description="Claim-to-evidence mapping for a run.",
            mime_type="application/json",
        ),
        MCPResourceDescriptor(
            uri="wenda://records/runs/{run_id}/graph",
            name="Run Record Graph",
            description="Append-only record DAG for a run.",
            mime_type="application/json",
        ),
    ]


def _local_mcp_prompt_descriptors() -> List[MCPPromptDescriptor]:
    return [
        MCPPromptDescriptor(
            name="knowledge_goal_loop",
            description="Compile a private-knowledge goal and run a bounded evidence-grounded loop.",
            arguments=[
                {"name": "goal", "required": True},
                {"name": "knowledge_base_ids", "required": False},
            ],
        ),
        MCPPromptDescriptor(
            name="evidence_graph_review",
            description="Review claims, evidence, citations, and record dependencies for a run.",
            arguments=[
                {"name": "run_id", "required": True},
            ],
        ),
    ]


def _mcp_read_resource(uri: str, params: Dict[str, Any]) -> Dict[str, Any]:
    state = get_state()
    if uri == "wenda://world/entities":
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": {
                        "entities": [item.model_dump(mode="json") for item in state.world_store.list_entities()],
                    },
                }
            ]
        }
    if uri == "wenda://world/relations":
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": {
                        "relations": [item.model_dump(mode="json") for item in state.world_store.list_relations()],
                    },
                }
            ]
        }
    run_id = str(params.get("run_id", ""))
    if uri.startswith("wenda://evidence/runs/"):
        run_id = uri.rsplit("/", 1)[-1] if not run_id else run_id
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": {
                        "claims": [item.model_dump(mode="json") for item in state.world_store.list_claims(run_id=run_id)],
                        "evidence": [item.model_dump(mode="json") for item in state.world_store.list_evidence(run_id=run_id)],
                    },
                }
            ]
        }
    if uri.startswith("wenda://records/runs/"):
        run_id = uri.rsplit("/", 2)[-2] if not run_id else run_id
        records = state.record_store.list_by_run(run_id)
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": {"records": [item.model_dump(mode="json") for item in records]},
                }
            ]
        }
    return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": "resource not found"}], "isError": True}


def _mcp_get_prompt(name: str, params: Dict[str, Any]) -> Dict[str, Any]:
    prompts = {item.name: item for item in _local_mcp_prompt_descriptors()}
    prompt = prompts.get(name)
    if prompt is None:
        return {"messages": [], "isError": True, "description": "prompt not found"}
    arguments = dict(params.get("arguments", {}))
    if name == "knowledge_goal_loop":
        goal = arguments.get("goal", "<goal>")
        return {
            "description": prompt.description,
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": "Create a Wenda OS goal and run a bounded evidence-grounded loop for: %s" % goal,
                    },
                }
            ],
        }
    run_id = arguments.get("run_id", "<run_id>")
    return {
        "description": prompt.description,
        "messages": [
            {
                "role": "user",
                "content": {
                    "type": "text",
                    "text": "Review Wenda OS evidence, records, context, and trace for run: %s" % run_id,
                },
            }
        ],
    }


def _jsonrpc_result(request_id: Optional[Any], result: Dict[str, Any]) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _jsonrpc_error(request_id: Optional[Any], code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _find_adapter(adapter_id: str) -> Optional[CompatibilityAdapter]:
    target = adapter_id.lower()
    for adapter in get_state().compatibility_adapters:
        if (
            adapter.adapter_id == adapter_id
            or adapter.protocol.lower() == target
            or adapter.name.lower().replace(" ", "-") == target
        ):
            return adapter
    return None


def _ensure_adapter_entity(adapter_id: str):
    adapter = _find_adapter(adapter_id)
    state = get_state()
    name = adapter.name if adapter else adapter_id
    status = adapter.status if adapter else "implemented"
    return state.world_store.register_entity(
        "agent",
        adapter_id,
        name,
        state=status,
        metadata={
            "adapter_id": adapter_id,
            "protocol": adapter.protocol if adapter else adapter_id,
            "kind": adapter.kind if adapter else "agent_framework",
        },
    )


def _record_type_for_event(event_type: str) -> RecordType:
    if event_type == "model":
        return "model_invocation"
    if event_type == "tool":
        return "tool_invocation"
    if event_type == "retrieval":
        return "retrieval"
    if event_type == "evidence":
        return "evidence"
    if event_type == "failure":
        return "failure"
    if event_type == "verification":
        return "verification"
    if event_type == "context":
        return "context"
    return "decision"


def _creator_for_event(event) -> str:
    if event.event_type == "model":
        return "model"
    if event.event_type == "tool":
        return "tool"
    return event.created_by


def _source_ref_text(source_refs: List[SourceRef], evidence: Dict[str, Any]) -> str:
    if source_refs:
        source = source_refs[0]
        return source.uri or source.chunk_id or source.document_id or source.title or ""
    return str(evidence.get("source_ref", ""))


def _citation_from_source_ref(source_ref: SourceRef) -> Optional[Citation]:
    if not source_ref.chunk_id:
        return None
    chunk = get_state().file_store.get_chunk(source_ref.chunk_id)
    if chunk is None:
        return Citation(
            chunk_id=source_ref.chunk_id,
            document_id=source_ref.document_id or "",
            title=source_ref.title or source_ref.chunk_id,
            snippet="",
            score=0.0,
        )
    document = get_state().file_store.get_document(chunk.document_id)
    return Citation(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        title=source_ref.title or (document.title if document else chunk.document_id),
        snippet=chunk.text[:240],
        score=0.8,
    )


def _link_claim_evidence(claim: Claim, evidence: Evidence) -> None:
    state = get_state()
    claim.supported_by.append(evidence.evidence_id)
    claim.supports.append(evidence.evidence_id)
    claim.status = "supported"
    state.world_store.update_claim(claim)
    state.world_store.add_relation_by_external(
        "supported_by",
        "claim",
        claim.claim_id,
        "evidence",
        evidence.evidence_id,
    )
    if evidence.source_chunk_id:
        state.world_store.add_relation_by_external(
            "references_source",
            "evidence",
            evidence.evidence_id,
            "chunk",
            evidence.source_chunk_id,
        )


def _register_external_tool_invocation(event, run_id: str, record: Record) -> List[str]:
    state = get_state()
    unauthorized: List[str] = []
    tool_name = event.tool_name or str(event.content.get("tool_name", "external_tool"))
    spec = state.tool_specs.get(tool_name)
    if spec is None:
        unauthorized.append("unknown tool: %s" % tool_name)
        tool_entity = state.world_store.register_entity(
            "tool",
            tool_name,
            tool_name,
            state="unknown",
            metadata={"source": "external_trace"},
        )
    else:
        if spec.permission_level in {"dangerous", "internal"}:
            unauthorized.append("unauthorized tool permission: %s" % tool_name)
        tool_entity = state.world_store.register_entity(
            "tool",
            spec.tool_id,
            spec.name,
            state=spec.status,
            metadata=spec.model_dump(mode="json"),
        )
    invocation_id = str(event.content.get("tool_invocation_id", event.event_id))
    invocation_entity = state.world_store.register_entity(
        "tool_invocation",
        invocation_id,
        tool_name,
        state=event.status or "imported",
        metadata={
            "run_id": run_id,
            "record_id": record.record_id,
            "input": event.input,
            "output": event.output,
        },
    )
    record_entity = state.world_store.get_entity_by_external("record", record.record_id)
    if record_entity is not None:
        state.world_store.add_relation("produces_record", invocation_entity.entity_id, record_entity.entity_id)
    state.world_store.add_relation("invokes_tool", invocation_entity.entity_id, tool_entity.entity_id)
    return unauthorized


def _register_external_model_event(event, record: Record) -> None:
    state = get_state()
    model_name = event.model or str(event.content.get("model", "external_model"))
    provider = state.world_store.register_entity(
        "model_provider",
        model_name,
        model_name,
        state="external",
        metadata={"source": "external_trace", "record_id": record.record_id},
    )
    record_entity = state.world_store.get_entity_by_external("record", record.record_id)
    if record_entity is not None:
        state.world_store.add_relation("produces_record", provider.entity_id, record_entity.entity_id)


def _evaluate_external_import(
    has_trace: bool,
    has_records: bool,
    has_evidence: bool,
    unauthorized_tools: List[str],
    errors: List[str],
) -> EvaluationResult:
    reasons: List[str] = []
    risk_flags: List[str] = []
    if not has_trace:
        reasons.append("missing trace events")
    if not has_records:
        reasons.append("missing records")
    if not has_evidence:
        reasons.append("missing evidence")
    if unauthorized_tools:
        risk_flags.extend(unauthorized_tools)
    if errors:
        reasons.extend(errors)
    passed = has_trace and has_records and has_evidence and not unauthorized_tools and not errors
    score = 1.0
    for condition in (has_trace, has_records, has_evidence, not unauthorized_tools, not errors):
        if not condition:
            score -= 0.2
    return EvaluationResult(
        passed=passed,
        score=max(0.0, round(score, 2)),
        reasons=reasons,
        risk_flags=risk_flags,
        suggestions=[] if passed else ["review imported trace, evidence, and tool permissions"],
    )


def _create_external_context_packet(
    run_id: str,
    goal_id: str,
    records: List[Optional[Record]],
    claim_ids: List[str],
    evidence_ids: List[str],
) -> ContextPacket:
    sources: List[ContextSource] = []
    for record in records:
        if record is None:
            continue
        sources.append(
            ContextSource(
                source_type="record",
                ref_id=record.record_id,
                reason="External adapter import record",
                verified=record.record_type in {"evidence", "verification"},
                token_estimate=80,
                content=record.model_dump(mode="json"),
            )
        )
    for claim_id in claim_ids:
        sources.append(
            ContextSource(
                source_type="claim",
                ref_id=claim_id,
                reason="Imported external claim",
                verified=True,
                token_estimate=40,
            )
        )
    for evidence_id in evidence_ids:
        sources.append(
            ContextSource(
                source_type="evidence",
                ref_id=evidence_id,
                reason="Imported external evidence",
                evidence_level="external",
                verified=True,
                token_estimate=40,
            )
        )
    plan = ContextPlan(
        goal_id=goal_id,
        run_id=run_id,
        phase="external",
        intent="Context packet for imported external agent run.",
        sources=sources,
        budget=ContextBudget(estimated_tokens=sum(source.token_estimate for source in sources)),
        sources_requested=["record", "claim", "evidence"],
    )
    return ContextPacket(
        context_plan_id=plan.context_plan_id,
        goal_id=goal_id,
        run_id=run_id,
        phase="external",
        plan=plan,
        sources=sources,
        content={
            "record_ids": [record.record_id for record in records if record is not None],
            "claim_ids": claim_ids,
            "evidence_ids": evidence_ids,
        },
        token_estimate=plan.budget.estimated_tokens,
        final_context="Imported external run context with %d records, %d claims, and %d evidence items."
        % (len([record for record in records if record is not None]), len(claim_ids), len(evidence_ids)),
        trace=ContextTrace(
            selected_source_ids=[source.source_id for source in sources],
            reasons=["external_adapter_import"],
            token_cost=plan.budget.estimated_tokens,
        ),
    )
