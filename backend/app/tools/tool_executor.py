from typing import Any, Callable, Dict, List, Optional

from backend.app.context.context_engine import ContextEngine
from backend.app.core.config import settings
from backend.app.core.errors import PermissionDeniedError
from backend.app.kernel.facade import KernelFacade
from backend.app.records.record_store import RecordStore
from backend.app.schemas.context import ContextPlan, ContextSource
from backend.app.schemas.record import Record, RecordCreateRequest, SourceRef
from backend.app.schemas.tool import ToolCard, ToolInvocation
from backend.app.schemas.trust import TrustCheckRequest
from backend.app.schemas.world import WorldStateSnapshot
from backend.app.storage.context_store import ContextStore
from backend.app.storage.file_store import FileStore
from backend.app.storage.vector_store import VectorStore
from backend.app.storage.world_store import WorldStore
from backend.app.tools.tool_spec import phase1_tool_specs
from backend.app.trust.secret_redactor import SecretRedactor


_SOURCE_ENTITIES = {
    "document_chunk": "chunk", "tool_output": "tool_invocation", "world_state_snapshot": "world_state_snapshot",
    "record": "record", "evidence_record": "record", "failure_record": "record", "decision_record": "record",
    "eval_result": "record", "claim": "claim", "evidence": "evidence",
}


class ToolExecutor:
    def __init__(
        self,
        file_store: FileStore,
        vector_store: VectorStore,
        record_store: RecordStore,
        specs: Dict[str, ToolCard] = None,
        world_store: Optional[WorldStore] = None,
        trust_service: Optional[Any] = None,
        tool_invocation_writer: Optional[Callable[[ToolInvocation], ToolInvocation]] = None,
        kernel: Optional[KernelFacade] = None,
        record_writer: Optional[Callable[[RecordCreateRequest], Record]] = None,
        context_store: Optional[ContextStore] = None,
    ) -> None:
        self.file_store = file_store
        self.vector_store = vector_store
        self.record_store = record_store
        self.world_store = world_store if world_store is not None else WorldStore()
        self.specs = specs if specs is not None else phase1_tool_specs()
        self.kernel = kernel if kernel is not None else KernelFacade()
        self.record_writer = record_writer
        self.context_store = context_store if context_store is not None else ContextStore()
        self.redactor = SecretRedactor()
        self.trust_service = trust_service
        self.tool_invocation_writer = tool_invocation_writer

    def list_specs(self, public_only: bool = False) -> List[ToolCard]:
        specs = self.specs.values()
        if public_only:
            specs = [
                spec for spec in specs
                if spec.permission_level == "safe"
                and getattr(spec, "status", None) == "implemented"
                and not spec.requires_human_approval
                and "public_api" in getattr(spec, "allowed_callers", [])
            ]
        return sorted(specs, key=lambda spec: spec.name)

    def invoke(self, tool_name: str, run_id: str, input_data: Dict[str, object]) -> ToolInvocation:
        return self.invoke_public(tool_name, run_id, input_data)

    def invoke_public(self, tool_name: str, run_id: str, input_data: Dict[str, object]) -> ToolInvocation:
        return self._invoke(tool_name, run_id, input_data, caller="public_api", public=True)

    def invoke_internal(
        self,
        tool_name: str,
        run_id: str,
        goal_id: str,
        input_data: Dict[str, object],
        caller: str = "loop_engine",
    ) -> ToolInvocation:
        payload = dict(input_data)
        payload["goal_id"] = goal_id
        return self._invoke(tool_name, run_id, payload, caller=caller, public=False)

    def _invoke(
        self,
        tool_name: str,
        run_id: str,
        input_data: Dict[str, object],
        caller: str,
        public: bool,
    ) -> ToolInvocation:
        spec = self.specs.get(tool_name)
        invocation = ToolInvocation(
            tool_id=getattr(spec, "tool_id", None) if spec else None,
            tool_name=tool_name,
            run_id=run_id,
            caller=caller,
            input=self.redactor.redact(input_data),
            status="running",
        )
        self._persist_invocation(invocation)
        try:
            level = spec.permission_level if spec else "unknown"
            permitted = self.kernel.check_permission(caller, "tool.invoke." + level, "tool:" + tool_name)
            # Trust checks receive the original input for secret detection.
            # The running invocation has already been persisted with secrets removed.
            pre_trust = self._trust_check(invocation, spec, input_data, {})
            if spec is None:
                raise PermissionDeniedError("unknown tool: %s" % tool_name)
            if spec.permission_level == "dangerous":
                raise PermissionDeniedError("dangerous tool is blocked: %s" % tool_name)
            if public and (spec.permission_level != "safe" or spec.requires_human_approval):
                raise PermissionDeniedError(
                    "tool is not public safe in phase 1: %s" % tool_name
                )
            if not permitted or caller not in getattr(spec, "allowed_callers", []):
                raise PermissionDeniedError(
                    "caller %s is not allowed to invoke tool: %s" % (caller, tool_name)
                )
            if spec.status != "implemented" or spec.requires_human_approval:
                raise PermissionDeniedError("tool is not executable: %s" % tool_name)
            if spec.permission_level == "internal":
                run = self.world_store.get_entity_by_external("run", run_id)
                if run and run.metadata.get("goal_id") not in (None, invocation.input["goal_id"]):
                    raise PermissionDeniedError("run belongs to another goal")
            if pre_trust is not None:
                if not pre_trust.allowed or pre_trust.requires_approval:
                    raise PermissionDeniedError(pre_trust.blocked_reason or "tool requires approval")
                invocation.input = pre_trust.redacted_input
            output = self._dispatch(tool_name, run_id, invocation.input)
            post_trust = self._trust_check(invocation, spec, invocation.input, output)
            if post_trust is not None and not post_trust.allowed:
                raise PermissionDeniedError(post_trust.blocked_reason or "tool output rejected")
            invocation.output = post_trust.redacted_output if post_trust else self.redactor.redact(output)
            invocation.status = "completed"
        except Exception as exc:
            invocation.status = "failed"
            invocation.error = self.redactor.redact(str(exc))
        self._persist_invocation(invocation)
        record = self._write_record(
            RecordCreateRequest(
                run_id=run_id,
                goal_id=str(invocation.input.get("goal_id", "unknown")),
                record_type="tool_invocation",
                phase="act",
                created_by="tool",
                visibility="internal",
                content=invocation.model_dump(mode="json"),
            )
        )
        invocation_entity = self.world_store.register_entity(
            "tool_invocation",
            invocation.tool_invocation_id,
            invocation.tool_name,
            state=invocation.status,
            metadata=invocation.model_dump(mode="json"),
        )
        self.world_store.add_relation_by_external(
            "invokes_tool", "run", run_id, "tool_invocation", invocation.tool_invocation_id,
        )
        self.world_store.add_relation_by_external(
            "produces_record", "tool_invocation", invocation.tool_invocation_id, "record", record.record_id,
        )
        if spec is not None:
            tool_entity = self.world_store.register_entity(
                "tool",
                getattr(spec, "tool_id", tool_name),
                tool_name,
                state=getattr(spec, "status", "active"),
                metadata=spec.model_dump(mode="json"),
            )
            self.world_store.add_relation("invokes_tool", invocation_entity.entity_id, tool_entity.entity_id)
        return invocation

    def _write_record(self, request: RecordCreateRequest) -> Record:
        if self.record_writer is not None:
            return self.record_writer(request)
        record = self.record_store.create(request)
        self.kernel.write_record(record)
        self.world_store.register_record(record)
        return record

    def _persist_invocation(self, invocation: ToolInvocation) -> None:
        if self.tool_invocation_writer is not None:
            self.tool_invocation_writer(invocation)

    def _trust_check(
        self,
        invocation: ToolInvocation,
        spec: object,
        input_data: Dict[str, object],
        output_data: Dict[str, object],
    ):
        if self.trust_service is None:
            return None
        return self.trust_service.check(
            TrustCheckRequest(
                actor=invocation.caller,
                action="tool.invoke",
                resource="tool:%s" % invocation.tool_name,
                tool_name=invocation.tool_name,
                permission_level=getattr(spec, "permission_level", None),
                run_id=invocation.run_id,
                goal_id=str(invocation.input.get("goal_id", "unknown")),
                input=dict(input_data),
                output=dict(output_data),
                workspace_id=invocation.workspace_id,
                project_id=invocation.project_id,
                created_by_user_id=invocation.created_by_user_id,
            ),
            tool_invocation_id=invocation.tool_invocation_id,
        )

    def _dispatch(self, tool_name: str, run_id: str, input_data: Dict[str, object]) -> Dict[str, object]:
        if tool_name == "search_knowledge":
            query = str(input_data.get("query", ""))
            kb_ids = input_data.get("knowledge_base_ids", ["kb_default"])
            if not isinstance(kb_ids, list):
                kb_ids = ["kb_default"]
            retrieval_type = str(input_data.get("retrieval_type", "keyword" if settings.phase1 else "hybrid"))
            chunks = self.vector_store.search(query, [str(item) for item in kb_ids], top_k=5, retrieval_type=retrieval_type)
            return {"chunks": [item.model_dump(mode="json") for item in chunks]}
        if tool_name == "read_record":
            record = self.record_store.get(str(input_data.get("record_id", "")))
            return {"record": record.model_dump(mode="json") if record else None}
        if tool_name == "write_record":
            source_refs = [
                SourceRef(**item) for item in input_data.get("source_refs", [])  # type: ignore[arg-type]
            ]
            record = self._write_record(
                RecordCreateRequest(
                    run_id=run_id,
                    goal_id=str(input_data.get("goal_id", "unknown")),
                    record_type=str(input_data.get("record_type", "decision")),  # type: ignore[arg-type]
                    phase=str(input_data.get("phase", "record")),  # type: ignore[arg-type]
                    created_by="tool",
                    visibility="internal",
                    content=dict(input_data.get("content", {})),  # type: ignore[arg-type]
                    source_refs=source_refs,
                )
            )
            return {"record": record.model_dump(mode="json")}
        if tool_name == "read_document_chunk":
            chunk = self.file_store.get_chunk(str(input_data.get("chunk_id", "")))
            return {"chunk": chunk.model_dump(mode="json") if chunk else None}
        if tool_name == "create_world_snapshot":
            snapshot = self._create_snapshot(run_id, str(input_data["goal_id"]), str(input_data.get("summary", "")))
            return {"world_snapshot_id": snapshot.snapshot_id, "world_snapshot": snapshot.model_dump(mode="json")}
        if tool_name == "create_context_packet":
            return self._create_packet(run_id, str(input_data["goal_id"]), input_data)
        raise PermissionDeniedError("unsupported tool: %s" % tool_name)

    def _create_snapshot(self, run_id: str, goal_id: str, summary: str) -> WorldStateSnapshot:
        snapshot = self.world_store.create_snapshot(run_id, goal_id, summary)
        self.world_store.register_entity(
            "world_state_snapshot", snapshot.snapshot_id, "World snapshot for %s" % run_id,
            metadata=snapshot.model_dump(mode="json"),
        )
        self.kernel.create_world_snapshot(snapshot)
        return snapshot

    def _create_packet(self, run_id: str, goal_id: str, data: Dict[str, Any]) -> Dict[str, object]:
        plan = ContextPlan.model_validate(data.get("plan", {}))
        if plan.run_id not in (None, run_id) or plan.goal_id not in (None, goal_id):
            raise ValueError("context plan belongs to another run or goal")
        plan.run_id, plan.goal_id = run_id, goal_id
        sources = [ContextSource.model_validate(item) for item in data.get("sources", plan.sources)]
        # A caller may select an existing world source, not replace its text
        # or attach a different run's record to this packet.
        for source in sources:
            kind = _SOURCE_ENTITIES.get(source.source_type)
            if not kind:
                continue
            entity = self.world_store.get_entity_by_external(kind, source.ref_id)
            if entity is None or (kind != "chunk" and entity.metadata.get("run_id") != run_id):
                raise ValueError("unknown or out-of-scope context source")
            source.content = self.redactor.redact(entity.metadata)
            source.token_estimate = max(1, len(str(source.content)) // 4)
        engine = ContextEngine()
        snapshot = self.world_store.get_snapshot_for_run(run_id)
        if snapshot is None:
            snapshot = self._create_snapshot(run_id, goal_id, "Before internal context build")
        prior = engine.runtime_sources(
            chunks=[], citations=[], tool_invocation_id=None, records=self.record_store.list_by_run(run_id),
            depends_on=[], world_snapshot=snapshot,
        )
        candidates = {(item.source_type, item.ref_id): item for item in sources + prior}
        packet = engine.build_packet(plan, list(candidates.values()), world_snapshot_id=snapshot.snapshot_id)
        payload = packet.model_dump(mode="json")
        self.context_store.add_packet(packet)
        self.kernel.register_resource("context_plan", plan.context_plan_id, plan.model_dump(mode="json"))
        self.kernel.create_context_packet(packet)
        self.world_store.register_entity(
            "context_packet", packet.context_packet_id, packet.context_packet_id, metadata=payload,
        )
        self.world_store.add_relation_by_external("uses_context", "run", run_id, "context_packet", packet.context_packet_id)
        for source in packet.sources:
            entity_type = _SOURCE_ENTITIES.get(source.source_type)
            if entity_type:
                self.world_store.add_relation_by_external(
                    "includes_context", "context_packet", packet.context_packet_id, entity_type, source.ref_id,
                )
        self._write_record(RecordCreateRequest(
            run_id=run_id, goal_id=goal_id, record_type="context", phase="act", created_by="tool",
            content=payload, world_entity_refs=[packet.context_packet_id],
        ))
        return {"context_packet_id": packet.context_packet_id, "context_packet": payload}
