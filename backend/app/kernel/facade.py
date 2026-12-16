from typing import List

from backend.app.compatibility.mcp_adapter import mcp_adapter_card, mcp_adapter_placeholder
from backend.app.core.config import settings
from backend.app.kernel.events import KernelEventBus
from backend.app.kernel.permissions import PermissionManager
from backend.app.kernel.resource_registry import ResourceRegistry
from backend.app.kernel.state import KernelState
from backend.app.schemas.compatibility import CompatibilityAdapter
from backend.app.schemas.evaluation import EvalCase
from backend.app.schemas.kernel import KernelEvent, OSCapability, OSManifest


class KernelFacade:
    """Thin phase-1 kernel facade for manifest and event capture."""

    def __init__(self) -> None:
        self.event_bus = KernelEventBus()
        self.resource_registry = ResourceRegistry()
        self.permissions = PermissionManager()
        self.state = KernelState()

    @property
    def events(self) -> List[KernelEvent]:
        return self.event_bus.list_events()

    def emit(self, event_type: str, actor: str = "system", target_ref: str = "", payload: dict = None) -> KernelEvent:
        return self.emit_event(event_type, source=actor, target=target_ref, payload=payload)

    def emit_event(self, event_type: str, source: str = "system", target: str = None, payload: dict = None) -> KernelEvent:
        return self.event_bus.emit(event_type, source=source, target=target, payload=payload)

    def register_resource(self, resource_type: str, resource_id: str, metadata: dict = None) -> dict:
        resource = self.resource_registry.register(resource_type, resource_id, metadata)
        self.emit_event(
            "resource.registered",
            source="kernel",
            target=resource_id,
            payload={"resource_type": resource_type},
        )
        return resource

    def check_permission(self, actor: str, action: str, resource: str) -> bool:
        allowed = self.permissions.check_permission(actor, action, resource)
        self.emit_event(
            "permission.checked",
            source=actor,
            target=resource,
            payload={"action": action, "allowed": allowed},
        )
        return allowed

    def write_record(self, record) -> object:
        self.register_resource("record", record.record_id, record.model_dump(mode="json"))
        return record

    def write_trace(self, trace) -> None:
        self.register_resource("trace", trace.trace_id, trace.model_dump(mode="json"))
        self.state.write_state(trace.run_id, {"trace_id": trace.trace_id, **trace.metadata})
        self.emit_event("trace.written", source="kernel", target=trace.run_id,
                        payload={"trace_id": trace.trace_id})

    def create_context_packet(self, packet) -> object:
        self.register_resource("context_packet", packet.context_packet_id, packet.model_dump(mode="json"))
        return packet

    def create_world_snapshot(self, snapshot) -> object:
        self.register_resource("world_state_snapshot", snapshot.snapshot_id, snapshot.model_dump(mode="json"))
        return snapshot

    def manifest(self) -> OSManifest:
        manifest = OSManifest(
            profile=settings.deployment_profile,
            planned=["Remote MCP client/server", "A2A federation", "External graph database",
                     "Multi-agent scheduling", "External framework execution"],
            positioning=(
                "Wenda OS is a local-first Agent OS that manages models, tools, "
                "knowledge, context, records, skills, permissions, evals, and "
                "external protocols through an operable world model."
            ),
            boundaries=[
                "not a base model",
                "not a single Agent Runtime",
                "not a RAG chat product",
                "not a generic RAG chat app",
                "not a Dify or Coze replacement",
                "not an unlimited autonomous Agent",
                "not a direct business application suite",
                "no default upload of user data for training",
            ],
            capabilities=[
                OSCapability(name="Wenda Kernel", status="implemented", description="Lightweight manifest, event, resource registry, permissions, and state facade.", modules=["backend.app.kernel"]),
                OSCapability(name="Wenda World Model", status="implemented", description="In-memory graph-shaped entities, relations, claims, evidence, and snapshots.", modules=["backend.app.schemas.world", "backend.app.world"]),
                OSCapability(name="Wenda Runtime", status="implemented", description="Goal and bounded loop runtime with retry and trace.", modules=["backend.app.agent"]),
                OSCapability(name="Wenda Context", status="implemented", description="Strategy-driven ContextPlan and ContextPacket assembly with quality and compare reports.", modules=["backend.app.context"]),
                OSCapability(name="Wenda Record", status="implemented", description="Append-only record ledger with dependencies and visibility.", modules=["backend.app.records"]),
                OSCapability(name="Wenda Evidence", status="implemented", description="Claim-to-citation evidence mapping for retrieved chunks.", modules=["backend.app.schemas.world"]),
                OSCapability(name="Wenda Tool & Protocol", status="implemented", description="ToolCard governance with local MCP and A2A compatibility surfaces.", modules=["backend.app.tools", "backend.app.compatibility"]),
                OSCapability(name="Wenda Skill Foundry", status="implemented", description="Successful runs can be extracted into draft SkillPackage assets.", modules=["backend.app.api.skills", "backend.app.storage.skill_store"]),
                OSCapability(name="Wenda Trust", status="implemented", description="Rule-based Trust checks, secret redaction, approval policy, and local sandbox audit for Phase 7.", modules=["backend.app.trust", "backend.app.tools.sandbox"]),
                OSCapability(name="Wenda Eval", status="implemented", description="Rule-based EvalCase CRUD, EvalSuite, RegressionRun, context strategy comparison, and local model comparison.", modules=["backend.app.evals"]),
                OSCapability(name="Wenda Shell / Control Plane", status="implemented", description="REST APIs plus local static OS Console for trace, evidence, context, approvals, skills, tools, and evals.", modules=["backend.app.api", "backend.app.static.console"]),
            ],
        )
        if settings.phase1:
            placeholders = {"Wenda Skill Foundry", "Wenda Trust", "Wenda Shell / Control Plane"}
            for capability in manifest.capabilities:
                if capability.name in placeholders:
                    capability.status = "placeholder"
                    capability.description = "Outside the Phase 1 demo. No service exposed."
                    capability.modules = []
                elif capability.name == "Wenda Tool & Protocol":
                    capability.description = "Local ToolCards, permission checks and invocation records."
                    capability.notes = "MCP is a non-executable placeholder."
                elif capability.name == "Wenda Eval":
                    capability.description = "Per-run grounding cases and per-attempt evaluation results."
        return manifest


def default_compatibility_adapters() -> List[CompatibilityAdapter]:
    if settings.phase1:
        return [mcp_adapter_placeholder()]
    return [
        CompatibilityAdapter(name="OpenAI Compatible", kind="model", protocol="openai-compatible", status="implemented", can_execute=True),
        CompatibilityAdapter(name="Ollama", kind="model", protocol="ollama", status="implemented", can_execute=True),
        mcp_adapter_card(),
        CompatibilityAdapter(name="A2A Agent Card and Callback Adapter", kind="agent_protocol", protocol="a2a", status="implemented", can_execute=True, notes="Phase 3 Agent Card export and local task callback ingestion; no multi-agent scheduler."),
        CompatibilityAdapter(name="OpenAI Agents Trace Adapter", kind="agent_framework", protocol="openai-agents", status="implemented", can_execute=True, notes="Imports protocol-equivalent trace payloads into Wenda OS run, records, world graph, and evidence graph."),
        CompatibilityAdapter(name="LangGraph Run Adapter", kind="agent_framework", protocol="langgraph", status="implemented", can_execute=True, notes="Imports state snapshots, steps, and tool events into Wenda OS record and world graphs."),
        CompatibilityAdapter(name="Generic External Run Adapter", kind="agent_framework", protocol="generic-external-run", status="implemented", can_execute=True, notes="Stable generic payload for future AutoGen, CrewAI, LlamaIndex, and other adapters."),
    ]


def default_eval_cases() -> List[EvalCase]:
    return [
        EvalCase(
            eval_case_id="eval_default_grounding",
            name="Default grounding and citation coverage",
            target_type="run",
            min_grounding_score=0.6,
            min_citation_coverage=0.5,
            expected_evidence=["citation"],
            must_include=["Citations"],
        ),
        EvalCase(
            eval_case_id="eval_external_compatibility_minimum",
            name="External adapter minimum compatibility check",
            target_type="run",
            min_grounding_score=0.0,
            min_citation_coverage=0.0,
            expected_evidence=["trace", "record", "evidence"],
            must_include=["Record", "Trace"],
        ),
    ]
