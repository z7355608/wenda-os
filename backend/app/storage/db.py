from threading import RLock
from typing import Dict, List, Optional

from backend.app.evals.eval_store import EvalStore

from backend.app.kernel.facade import (
    KernelFacade,
    default_compatibility_adapters,
)
from backend.app.records.record_store import RecordStore
from backend.app.schemas.approval import ApprovalRequest
from backend.app.schemas.record import Record, RecordCreateRequest
from backend.app.schemas.compatibility import (
    A2AAgentCardImport,
    A2ATask,
    A2ATaskEvent,
    AdapterBinding,
    CompatibilityAdapter,
    MCPServerRegistration,
    MCPSession,
)
from backend.app.schemas.context import ContextPacket, ContextPlan
from backend.app.schemas.document import Document
from backend.app.schemas.evaluation import (
    ContextStrategyComparisonRun,
    EvalCase,
    EvalSuite,
    EvalSuiteRun,
    ModelComparisonRun,
    RegressionRun,
    SkillDriftRun,
)
from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.identity import (
    DEFAULT_PROJECT_ID,
    DEFAULT_USER_ID,
    DEFAULT_WORKSPACE_ID,
    AccessPolicy,
    Project,
    User,
    Workspace,
)
from backend.app.schemas.rag import RagDebugTrace
from backend.app.schemas.run import LoopRun, RunCheckpoint
from backend.app.schemas.skill import SkillEvalRun, SkillExecutionRun, SkillPackage, SkillVersion
from backend.app.schemas.tool import ToolCard, ToolInvocation
from backend.app.schemas.trust import TrustAuditRecord
from backend.app.schemas.world import WorldStateSnapshot
from backend.app.storage.context_store import ContextStore
from backend.app.storage.file_store import FileStore
from backend.app.storage.graph_db import SQLiteGraphDatabase
from backend.app.storage.migrations import SQLiteMigrationManager
from backend.app.storage.persistent_store import SQLiteStateStore
from backend.app.storage.skill_store import SkillStore
from backend.app.storage.vector_store import VectorStore
from backend.app.storage.world_store import WorldStore
from backend.app.tools.tool_spec import phase1_tool_specs
from backend.app.core.config import settings


class AppState:
    """In-memory application state for phase 1."""

    def __init__(self, state_db_path: Optional[str] = None) -> None:
        self.persistent_store = SQLiteStateStore(":memory:" if settings.phase1 else state_db_path or settings.state_db_path)
        self.file_store = FileStore(self.persistent_store)
        self.vector_store = VectorStore(self.file_store)
        self.record_store = RecordStore(self.persistent_store)
        graph_path = ":memory:" if settings.phase1 else settings.graph_db_path
        self.graph_db = None if settings.phase1 else SQLiteGraphDatabase(graph_path)
        self.migration_manager = SQLiteMigrationManager(self.persistent_store, graph_path)
        self.applied_migrations = [] if settings.phase1 else self.migration_manager.apply_all()
        self.world_store = WorldStore(graph_db=self.graph_db)
        self.context_store = ContextStore(self.persistent_store)
        self.skill_store = SkillStore(self.persistent_store)
        self.kernel = KernelFacade()
        self.compatibility_adapters: List[CompatibilityAdapter] = default_compatibility_adapters()
        self.eval_store = EvalStore(self.persistent_store)
        self.eval_cases: List[EvalCase] = self.eval_store.list_cases()
        self.eval_cases_by_id: Dict[str, EvalCase] = {item.eval_case_id: item for item in self.eval_cases}
        self.eval_suites: Dict[str, EvalSuite] = {}
        self.eval_suite_runs: Dict[str, EvalSuiteRun] = {}
        self.regression_runs: Dict[str, RegressionRun] = {}
        self.model_comparison_runs: Dict[str, ModelComparisonRun] = {}
        self.context_strategy_comparison_runs: Dict[str, ContextStrategyComparisonRun] = {}
        self.skill_drift_runs: Dict[str, SkillDriftRun] = {}
        self.context_plans: Dict[str, ContextPlan] = {}
        self.tool_specs: Dict[str, ToolCard] = {}
        self.users: Dict[str, User] = {}
        self.workspaces: Dict[str, Workspace] = {}
        self.projects: Dict[str, Project] = {}
        self.access_policies: Dict[str, AccessPolicy] = {}
        self.goals: Dict[str, GoalSpec] = {}
        self.runs: Dict[str, LoopRun] = {}
        self.traces: Dict[str, RagDebugTrace] = {}
        self.approvals: Dict[str, ApprovalRequest] = {}
        self.checkpoints: Dict[str, RunCheckpoint] = {}
        self.checkpoints_by_run: Dict[str, List[str]] = {}
        self.skill_executions: Dict[str, SkillExecutionRun] = {}
        self.skill_executions_by_skill: Dict[str, List[str]] = {}
        self.tool_invocations: Dict[str, ToolInvocation] = {}
        self.trust_audits: Dict[str, TrustAuditRecord] = {}
        self.trust_audits_by_tool_invocation: Dict[str, List[str]] = {}
        self.mcp_servers: Dict[str, MCPServerRegistration] = {}
        self.mcp_sessions: Dict[str, MCPSession] = {}
        self.a2a_agent_cards: Dict[str, A2AAgentCardImport] = {}
        self.a2a_tasks: Dict[str, A2ATask] = {}
        self.a2a_task_events_by_task: Dict[str, List[A2ATaskEvent]] = {}
        self.adapter_bindings: Dict[str, AdapterBinding] = {}
        self._lock = RLock()
        for payload in self.persistent_store.list_payloads("run"):
            run = LoopRun.model_validate(payload)
            self.runs[run.run_id] = run
        self.world_store.restore_runs({run.run_id: run.goal_id for run in self.runs.values()})
        self._ensure_default_identity()
        self._register_boot_resources()
        self._hydrate_persistent_state()

    def _register_boot_resources(self) -> None:
        for kb in self.file_store.list_knowledge_bases():
            self.kernel.register_resource("knowledge_base", kb.knowledge_base_id, kb.model_dump(mode="json"))
            self.world_store.register_entity(
                "knowledge_base",
                kb.knowledge_base_id,
                kb.name,
                metadata=kb.model_dump(mode="json"),
            )
        for document in self.file_store.list_documents():
            self.kernel.register_resource("document", document.document_id, document.model_dump(mode="json"))
            document_entity = self.world_store.register_entity(
                "document",
                document.document_id,
                document.title,
                metadata=document.model_dump(mode="json"),
            )
            kb_entity = self.world_store.get_entity_by_external("knowledge_base", document.knowledge_base_id)
            if kb_entity:
                self.world_store.add_relation("contains", kb_entity.entity_id, document_entity.entity_id)
            for chunk in self.file_store.get_chunks(document.document_id):
                self.kernel.register_resource("chunk", chunk.chunk_id, chunk.model_dump(mode="json"))
                chunk_entity = self.world_store.register_entity(
                    "chunk",
                    chunk.chunk_id,
                    chunk.section_title or chunk.chunk_id,
                    metadata=chunk.model_dump(mode="json"),
                )
                self.world_store.add_relation("contains", document_entity.entity_id, chunk_entity.entity_id)
        tools = phase1_tool_specs()
        # Retain the installation's object IDs on restart without trusting saved
        # tool definitions or permissions. New built-ins get an ID on first use.
        for tool in tools.values():
            tool.tool_id = self.persistent_store.append_local_payload(
                "builtin_id", "tool:" + tool.name, {"id": tool.tool_id}
            )["id"]
            self.register_tool_card(tool)
        for provider in ("compatible", "ollama"):
            self.kernel.register_resource("model_provider", provider, {"status": "private_adapter"})
            self.world_store.register_entity(
                "model_provider",
                provider,
                provider,
                metadata={"status": "private_adapter"},
            )
        for eval_case in self.eval_cases:
            self.kernel.register_resource("eval_case", eval_case.eval_case_id, eval_case.model_dump(mode="json"))
            self.world_store.register_entity(
                "eval_case",
                eval_case.eval_case_id,
                eval_case.name,
                metadata=eval_case.model_dump(mode="json"),
            )
        for adapter in self.compatibility_adapters:
            adapter.adapter_id = self.persistent_store.append_local_payload(
                "builtin_id", "adapter:" + adapter.protocol, {"id": adapter.adapter_id}
            )["id"]
            self.world_store.register_entity(
                "tool" if adapter.kind == "tool_protocol" else "agent",
                adapter.adapter_id,
                adapter.name,
                state=adapter.status,
                metadata=adapter.model_dump(mode="json"),
            )

    def _ensure_default_identity(self) -> None:
        user = User()
        workspace = Workspace()
        project = Project()
        policy = AccessPolicy()
        self.users[user.user_id] = user
        self.workspaces[workspace.workspace_id] = workspace
        self.projects[project.project_id] = project
        self.access_policies[policy.policy_id] = policy
        for kind, object_id, model, state in (
            ("user", user.user_id, user, user.role),
            ("workspace", workspace.workspace_id, workspace, "active"),
            ("project", project.project_id, project, "active"),
        ):
            self.persistent_store.save_model(kind, object_id, model, status=state)
            self.kernel.register_resource(kind, object_id, model.model_dump(mode="json"))
            self.world_store.register_entity(kind, object_id, getattr(model, "name", object_id), state=state, metadata=model.model_dump(mode="json"))
        self.persistent_store.save_model("access_policy", policy.policy_id, policy, status=policy.role)

    def _hydrate_persistent_state(self) -> None:
        graph_db = self.world_store.graph_db
        self.world_store.graph_db = None
        try:
            self._hydrate_persistent_state_in_memory()
        finally:
            self.world_store.graph_db = graph_db

    def _hydrate_persistent_state_in_memory(self) -> None:
        for payload in self.persistent_store.list_payloads("goal"):
            goal = GoalSpec.model_validate(payload)
            self.goals[goal.goal_id] = goal
            self.world_store.register_entity("goal", goal.goal_id, goal.user_intent[:80], metadata=goal.model_dump(mode="json"))
        for run in self.runs.values():
            self._register_run_world(run)
        for payload in self.persistent_store.list_payloads("record"):
            record = Record.model_validate(payload)
            try:
                self.record_store.add(record)
            except Exception:
                pass
            self.world_store.register_record(record)
        for payload in self.persistent_store.list_payloads("context_packet"):
            packet = ContextPacket.model_validate(payload)
            self.context_store.add_packet(packet)
            self.world_store.register_entity("context_packet", packet.context_packet_id,
                                             packet.context_packet_id, metadata=payload)
        for payload in self.persistent_store.list_payloads("context_plan"):
            plan = ContextPlan.model_validate(payload)
            self.context_plans[plan.context_plan_id] = plan
        for payload in self.persistent_store.list_payloads("rag_trace"):
            trace = RagDebugTrace.model_validate(payload)
            self.traces[trace.run_id] = trace
        for payload in self.persistent_store.list_payloads("eval_case"):
            eval_case = EvalCase.model_validate(payload)
            self.eval_cases_by_id[eval_case.eval_case_id] = eval_case
            self.world_store.register_entity(
                "eval_case",
                eval_case.eval_case_id,
                eval_case.name,
                state=eval_case.status,
                metadata=eval_case.model_dump(mode="json"),
            )
        self.eval_cases = self._reusable_cases()
        for payload in self.persistent_store.list_payloads("eval_suite"):
            suite = EvalSuite.model_validate(payload)
            self.eval_suites[suite.eval_suite_id] = suite
            self.world_store.register_entity(
                "eval_suite",
                suite.eval_suite_id,
                suite.name,
                state=suite.status,
                metadata=suite.model_dump(mode="json"),
            )
        for payload in self.persistent_store.list_payloads("eval_suite_run"):
            suite_run = EvalSuiteRun.model_validate(payload)
            self.eval_suite_runs[suite_run.eval_suite_run_id] = suite_run
            self.world_store.register_entity(
                "eval_suite_run",
                suite_run.eval_suite_run_id,
                suite_run.eval_suite_id,
                state=suite_run.status,
                metadata=suite_run.model_dump(mode="json"),
            )
            self.world_store.add_relation_by_external(
                "evaluates",
                "eval_suite_run",
                suite_run.eval_suite_run_id,
                "eval_suite",
                suite_run.eval_suite_id,
            )
        for payload in self.persistent_store.list_payloads("regression_run"):
            regression_run = RegressionRun.model_validate(payload)
            self.regression_runs[regression_run.regression_run_id] = regression_run
            self.world_store.register_entity(
                "regression_run",
                regression_run.regression_run_id,
                "regression",
                state="passed" if regression_run.result.passed else "failed",
                metadata=regression_run.model_dump(mode="json"),
            )
        for payload in self.persistent_store.list_payloads("model_comparison_run"):
            model_run = ModelComparisonRun.model_validate(payload)
            self.model_comparison_runs[model_run.model_comparison_run_id] = model_run
            self.world_store.register_entity(
                "model_comparison_run",
                model_run.model_comparison_run_id,
                model_run.best_provider or "model_comparison",
                metadata=model_run.model_dump(mode="json"),
            )
        for payload in self.persistent_store.list_payloads("context_strategy_comparison_run"):
            context_run = ContextStrategyComparisonRun.model_validate(payload)
            self.context_strategy_comparison_runs[context_run.context_strategy_comparison_run_id] = context_run
            self.world_store.register_entity(
                "context_strategy_comparison_run",
                context_run.context_strategy_comparison_run_id,
                "context_strategy_comparison",
                metadata=context_run.model_dump(mode="json"),
            )
        for payload in self.persistent_store.list_payloads("skill_drift_run"):
            drift_run = SkillDriftRun.model_validate(payload)
            self.skill_drift_runs[drift_run.skill_drift_run_id] = drift_run
            self.world_store.register_entity(
                "skill_drift_run",
                drift_run.skill_drift_run_id,
                drift_run.skill_id,
                state="passed" if drift_run.result.passed else "failed",
                metadata=drift_run.model_dump(mode="json"),
            )
        for payload in self.persistent_store.list_payloads("skill"):
            skill = SkillPackage.model_validate(payload)
            try:
                self.skill_store.add(skill)
            except Exception:
                self.skill_store.update(skill)
            self.world_store.register_entity("skill", skill.skill_id, skill.name, state=skill.status, metadata=skill.model_dump(mode="json"))
        for payload in self.persistent_store.list_payloads("skill_version"):
            version = SkillVersion.model_validate(payload)
            try:
                self.skill_store.add_version(version)
            except Exception:
                pass
            self.world_store.register_entity("skill_version", version.skill_version_id, "%s@%s" % (version.skill_id, version.version), state=version.action, metadata=version.model_dump(mode="json"))
            self.world_store.add_relation_by_external("version_of", "skill_version", version.skill_version_id, "skill", version.skill_id)
        for payload in self.persistent_store.list_payloads("skill_eval_run"):
            eval_run = SkillEvalRun.model_validate(payload)
            try:
                self.skill_store.add_eval_run(eval_run)
            except Exception:
                pass
            self.world_store.register_entity("skill_eval_run", eval_run.skill_eval_run_id, eval_run.skill_eval_run_id, state="passed" if eval_run.result.passed else "failed", metadata=eval_run.model_dump(mode="json"))
        for payload in self.persistent_store.list_payloads("approval"):
            approval = ApprovalRequest.model_validate(payload)
            self.approvals[approval.approval_id] = approval
            self.world_store.register_entity("approval", approval.approval_id, approval.action_type, state=approval.status, metadata=approval.model_dump(mode="json"))
        for payload in self.persistent_store.list_payloads("tool_invocation"):
            invocation = ToolInvocation.model_validate(payload)
            self.tool_invocations[invocation.tool_invocation_id] = invocation
            self.world_store.register_entity("tool_invocation", invocation.tool_invocation_id, invocation.tool_name, state=invocation.status, metadata=invocation.model_dump(mode="json"))
        for payload in self.persistent_store.list_payloads("trust_audit"):
            audit = TrustAuditRecord.model_validate(payload)
            self._cache_trust_audit(audit)
            self._register_trust_audit_world(audit)
        for payload in self.persistent_store.list_payloads("mcp_server"):
            server = MCPServerRegistration.model_validate(payload)
            self.mcp_servers[server.server_id] = server
            self._register_mcp_server_world(server)
        for payload in self.persistent_store.list_payloads("mcp_session"):
            session = MCPSession.model_validate(payload)
            self.mcp_sessions[session.session_id] = session
            self._register_mcp_session_world(session)
        for payload in self.persistent_store.list_payloads("a2a_agent_card"):
            imported_card = A2AAgentCardImport.model_validate(payload)
            self.a2a_agent_cards[imported_card.card.name] = imported_card
            self._register_a2a_agent_card_world(imported_card)
        for payload in self.persistent_store.list_payloads("a2a_task"):
            task = A2ATask.model_validate(payload)
            self.a2a_tasks[task.task_id] = task
            self._register_a2a_task_world(task)
        for payload in self.persistent_store.list_payloads("a2a_task_event"):
            event = A2ATaskEvent.model_validate(payload)
            self.a2a_task_events_by_task.setdefault(event.task_id, []).append(event)
            self._register_a2a_task_event_world(event)
        for payload in self.persistent_store.list_payloads("adapter_binding"):
            binding = AdapterBinding.model_validate(payload)
            self.adapter_bindings[binding.adapter_id] = binding
            self._register_adapter_binding_world(binding)
        for payload in self.persistent_store.list_payloads("run_checkpoint"):
            checkpoint = RunCheckpoint.model_validate(payload)
            self.checkpoints[checkpoint.checkpoint_id] = checkpoint
            self.checkpoints_by_run.setdefault(checkpoint.run_id, []).append(checkpoint.checkpoint_id)
            self.world_store.register_entity("run_checkpoint", checkpoint.checkpoint_id, checkpoint.phase, state="active", metadata=checkpoint.model_dump(mode="json"))
            self.world_store.add_relation_by_external("checkpoint_of", "run_checkpoint", checkpoint.checkpoint_id, "run", checkpoint.run_id)
        for payload in self.persistent_store.list_payloads("skill_execution"):
            execution = SkillExecutionRun.model_validate(payload)
            self.skill_executions[execution.execution_id] = execution
            self.skill_executions_by_skill.setdefault(execution.skill_id, []).append(execution.execution_id)
            self.world_store.register_entity("skill_execution", execution.execution_id, execution.skill_id, state=execution.status, metadata=execution.model_dump(mode="json"))

    def add_goal(self, goal: GoalSpec) -> GoalSpec:
        with self._lock:
            self.goals[goal.goal_id] = goal
        self.persistent_store.save_model("goal", goal.goal_id, goal, workspace_id=goal.workspace_id, project_id=goal.project_id)
        self.kernel.register_resource("goal", goal.goal_id, goal.model_dump(mode="json"))
        self.world_store.register_entity(
            "goal",
            goal.goal_id,
            goal.user_intent[:80],
            metadata=goal.model_dump(mode="json"),
        )
        self.kernel.emit("goal.created", target_ref=goal.goal_id)
        return goal

    def get_goal(self, goal_id: str) -> Optional[GoalSpec]:
        with self._lock:
            return self.goals.get(goal_id)

    def add_run(self, run: LoopRun) -> LoopRun:
        with self._lock:
            self.runs[run.run_id] = run
        self.persistent_store.save_model("run", run.run_id, run, status=run.status, workspace_id=run.workspace_id, project_id=run.project_id)
        self.kernel.register_resource("run", run.run_id, run.model_dump(mode="json"))
        self._register_run_world(run)
        self.kernel.emit("run.updated", target_ref=run.run_id, payload={"status": run.status})
        return run

    def _register_run_world(self, run: LoopRun) -> None:
        self.world_store.register_entity(
            "run",
            run.run_id,
            run.run_id,
            state=run.status,
            metadata=run.model_dump(mode="json"),
        )
        self.world_store.add_relation_by_external(
            "has_run",
            "goal",
            run.goal_id,
            "run",
            run.run_id,
        )

    def get_run(self, run_id: str) -> Optional[LoopRun]:
        with self._lock:
            return self.runs.get(run_id)

    def add_trace(self, trace: RagDebugTrace) -> RagDebugTrace:
        with self._lock:
            self.traces[trace.run_id] = trace
        self.kernel.write_trace(trace)
        run = self.get_run(trace.run_id)
        self.persistent_store.save_model(
            "rag_trace",
            trace.trace_id,
            trace,
            status="active",
            workspace_id=run.workspace_id if run else DEFAULT_WORKSPACE_ID,
            project_id=run.project_id if run else DEFAULT_PROJECT_ID,
        )
        return trace

    def add_record(self, request: RecordCreateRequest) -> Record:
        record = self.record_store.create(request)
        self.kernel.write_record(record)
        self.world_store.register_record(record)
        return record

    def get_trace(self, run_id: str) -> Optional[RagDebugTrace]:
        with self._lock:
            return self.traces.get(run_id)

    def add_context_packet(self, packet: ContextPacket) -> ContextPacket:
        self.context_store.add_packet(packet)
        self.world_store.register_entity(
            "context_packet",
            packet.context_packet_id,
            packet.context_packet_id,
            metadata=packet.model_dump(mode="json"),
        )
        self.kernel.create_context_packet(packet)
        self.world_store.add_relation_by_external(
            "uses_context",
            "run",
            packet.run_id,
            "context_packet",
            packet.context_packet_id,
        )
        return packet

    def get_context_packet_for_run(self, run_id: str) -> Optional[ContextPacket]:
        return self.context_store.get_packet_for_run(run_id)

    def add_context_plan(self, plan: ContextPlan) -> ContextPlan:
        with self._lock:
            self.context_plans[plan.context_plan_id] = plan
        self.persistent_store.save_model("context_plan", plan.context_plan_id, plan, status=plan.phase)
        self.kernel.register_resource("context_plan", plan.context_plan_id, plan.model_dump(mode="json"))
        return plan

    def get_context_plan(self, context_plan_id: str) -> Optional[ContextPlan]:
        with self._lock:
            return self.context_plans.get(context_plan_id)

    def add_world_snapshot(self, snapshot: WorldStateSnapshot) -> WorldStateSnapshot:
        self.world_store.register_entity(
            "world_state_snapshot",
            snapshot.snapshot_id,
            "World snapshot for %s" % snapshot.run_id,
            metadata=snapshot.model_dump(mode="json"),
        )
        self.kernel.create_world_snapshot(snapshot)
        return snapshot

    def register_tool_card(self, tool: ToolCard, *, replace: bool = True) -> ToolCard:
        with self._lock:
            if not replace and tool.name in self.tool_specs:
                raise ValueError("tool name already registered")
            self.tool_specs[tool.name] = tool
        self.kernel.register_resource("tool", tool.tool_id, tool.model_dump(mode="json"))
        self.world_store.register_entity(
            "tool",
            tool.tool_id,
            tool.name,
            state=tool.status,
            metadata=tool.model_dump(mode="json"),
        )
        return tool

    def list_eval_cases(self, include_deleted: bool = False) -> List[EvalCase]:
        with self._lock:
            cases = list(self.eval_cases_by_id.values())
        if not include_deleted:
            cases = [item for item in cases if item.status != "deleted"]
        return sorted(cases, key=self._eval_case_sort_key)

    def add_eval_case(self, eval_case: EvalCase) -> EvalCase:
        with self._lock:
            self.eval_cases_by_id[eval_case.eval_case_id] = eval_case
            if not eval_case.template_id:
                self.eval_cases = self._reusable_cases()
        self.persistent_store.save_model("eval_case", eval_case.eval_case_id, eval_case, status=eval_case.status)
        self.kernel.register_resource("eval_case", eval_case.eval_case_id, eval_case.model_dump(mode="json"))
        self.world_store.register_entity("eval_case", eval_case.eval_case_id, eval_case.name, state=eval_case.status, metadata=eval_case.model_dump(mode="json"))
        return eval_case

    def get_eval_case(self, eval_case_id: str) -> Optional[EvalCase]:
        with self._lock:
            return self.eval_cases_by_id.get(eval_case_id)

    def _reusable_cases(self) -> List[EvalCase]:
        # Frozen run inputs must not be copied into unrelated skill packages.
        return sorted((c for c in self.eval_cases_by_id.values() if not c.template_id),
                      key=self._eval_case_sort_key)

    def _eval_case_sort_key(self, eval_case: EvalCase):
        priority = {
            "eval_default_grounding": 0,
            "eval_external_compatibility_minimum": 1,
        }.get(eval_case.eval_case_id, 10)
        return (priority, eval_case.created_at, eval_case.eval_case_id)

    def add_eval_suite(self, suite: EvalSuite) -> EvalSuite:
        with self._lock:
            self.eval_suites[suite.eval_suite_id] = suite
        self.persistent_store.save_model("eval_suite", suite.eval_suite_id, suite, status=suite.status)
        self.kernel.register_resource("eval_suite", suite.eval_suite_id, suite.model_dump(mode="json"))
        self.world_store.register_entity("eval_suite", suite.eval_suite_id, suite.name, state=suite.status, metadata=suite.model_dump(mode="json"))
        return suite

    def list_eval_suites(self) -> List[EvalSuite]:
        with self._lock:
            suites = list(self.eval_suites.values())
        return sorted(suites, key=lambda item: item.created_at)

    def get_eval_suite(self, eval_suite_id: str) -> Optional[EvalSuite]:
        with self._lock:
            return self.eval_suites.get(eval_suite_id)

    def add_eval_suite_run(self, suite_run: EvalSuiteRun) -> EvalSuiteRun:
        with self._lock:
            self.eval_suite_runs[suite_run.eval_suite_run_id] = suite_run
        self.persistent_store.save_model("eval_suite_run", suite_run.eval_suite_run_id, suite_run, status=suite_run.status)
        entity = self.world_store.register_entity("eval_suite_run", suite_run.eval_suite_run_id, suite_run.eval_suite_id, state=suite_run.status, metadata=suite_run.model_dump(mode="json"))
        self.world_store.add_relation_by_external("evaluates", "eval_suite_run", suite_run.eval_suite_run_id, "eval_suite", suite_run.eval_suite_id)
        if suite_run.run_id:
            self.world_store.add_relation_by_external("produces_record", "run", suite_run.run_id, "eval_suite_run", suite_run.eval_suite_run_id)
        self.kernel.register_resource("eval_suite_run", suite_run.eval_suite_run_id, suite_run.model_dump(mode="json"))
        return suite_run

    def get_eval_suite_run(self, eval_suite_run_id: str) -> Optional[EvalSuiteRun]:
        with self._lock:
            return self.eval_suite_runs.get(eval_suite_run_id)

    def add_regression_run(self, regression_run: RegressionRun) -> RegressionRun:
        with self._lock:
            self.regression_runs[regression_run.regression_run_id] = regression_run
        self.persistent_store.save_model("regression_run", regression_run.regression_run_id, regression_run, status="passed" if regression_run.result.passed else "failed")
        self.world_store.register_entity("regression_run", regression_run.regression_run_id, "regression", state="passed" if regression_run.result.passed else "failed", metadata=regression_run.model_dump(mode="json"))
        return regression_run

    def get_regression_run(self, regression_run_id: str) -> Optional[RegressionRun]:
        with self._lock:
            return self.regression_runs.get(regression_run_id)

    def add_model_comparison_run(self, model_run: ModelComparisonRun) -> ModelComparisonRun:
        with self._lock:
            self.model_comparison_runs[model_run.model_comparison_run_id] = model_run
        self.persistent_store.save_model("model_comparison_run", model_run.model_comparison_run_id, model_run, status=model_run.best_provider or "completed")
        self.world_store.register_entity("model_comparison_run", model_run.model_comparison_run_id, model_run.best_provider or "model_comparison", metadata=model_run.model_dump(mode="json"))
        return model_run

    def add_context_strategy_comparison_run(self, context_run: ContextStrategyComparisonRun) -> ContextStrategyComparisonRun:
        with self._lock:
            self.context_strategy_comparison_runs[context_run.context_strategy_comparison_run_id] = context_run
        self.persistent_store.save_model("context_strategy_comparison_run", context_run.context_strategy_comparison_run_id, context_run, status="completed")
        self.world_store.register_entity("context_strategy_comparison_run", context_run.context_strategy_comparison_run_id, "context_strategy_comparison", metadata=context_run.model_dump(mode="json"))
        return context_run

    def add_skill_drift_run(self, drift_run: SkillDriftRun) -> SkillDriftRun:
        with self._lock:
            self.skill_drift_runs[drift_run.skill_drift_run_id] = drift_run
        self.persistent_store.save_model("skill_drift_run", drift_run.skill_drift_run_id, drift_run, status="passed" if drift_run.result.passed else "failed")
        self.world_store.register_entity("skill_drift_run", drift_run.skill_drift_run_id, drift_run.skill_id, state="passed" if drift_run.result.passed else "failed", metadata=drift_run.model_dump(mode="json"))
        return drift_run

    def register_knowledge_base(self, knowledge_base) -> None:
        self.kernel.register_resource("knowledge_base", knowledge_base.knowledge_base_id, knowledge_base.model_dump(mode="json"))
        self.world_store.register_entity(
            "knowledge_base",
            knowledge_base.knowledge_base_id,
            knowledge_base.name,
            metadata=knowledge_base.model_dump(mode="json"),
        )
        self.kernel.emit("knowledge_base.registered", target_ref=knowledge_base.knowledge_base_id)

    def register_document(self, document: Document) -> None:
        self.kernel.register_resource("document", document.document_id, document.model_dump(mode="json"))
        document_entity = self.world_store.register_entity(
            "document",
            document.document_id,
            document.title,
            metadata=document.model_dump(mode="json"),
        )
        kb_entity = self.world_store.get_entity_by_external("knowledge_base", document.knowledge_base_id)
        if kb_entity is not None:
            self.world_store.add_relation("contains", kb_entity.entity_id, document_entity.entity_id)
        for chunk in self.file_store.get_chunks(document.document_id):
            self.kernel.register_resource("chunk", chunk.chunk_id, chunk.model_dump(mode="json"))
            chunk_entity = self.world_store.register_entity(
                "chunk",
                chunk.chunk_id,
                chunk.section_title or chunk.chunk_id,
                metadata=chunk.model_dump(mode="json"),
            )
            self.world_store.add_relation("contains", document_entity.entity_id, chunk_entity.entity_id)
        self.kernel.emit("document.indexed", target_ref=document.document_id)

    def add_approval(self, approval: ApprovalRequest) -> ApprovalRequest:
        with self._lock:
            self.approvals[approval.approval_id] = approval
        self.persistent_store.save_model("approval", approval.approval_id, approval, status=approval.status, workspace_id=approval.workspace_id, project_id=approval.project_id)
        approval_entity = self.world_store.register_entity("approval", approval.approval_id, approval.action_type, state=approval.status, metadata=approval.model_dump(mode="json"))
        run_entity = self.world_store.get_entity_by_external("run", approval.run_id) if approval.run_id else None
        if run_entity is not None:
            self.world_store.add_relation("controls", approval_entity.entity_id, run_entity.entity_id)
        self.kernel.register_resource("approval", approval.approval_id, approval.model_dump(mode="json"))
        self.kernel.emit("approval.updated", target_ref=approval.approval_id, payload={"status": approval.status})
        return approval

    def add_tool_invocation(self, invocation: ToolInvocation) -> ToolInvocation:
        with self._lock:
            self.tool_invocations[invocation.tool_invocation_id] = invocation
        self.persistent_store.save_model(
            "tool_invocation",
            invocation.tool_invocation_id,
            invocation,
            status=invocation.status,
            workspace_id=invocation.workspace_id,
            project_id=invocation.project_id,
        )
        self.world_store.register_entity(
            "tool_invocation",
            invocation.tool_invocation_id,
            invocation.tool_name,
            state=invocation.status,
            metadata=invocation.model_dump(mode="json"),
        )
        self.kernel.register_resource("tool_invocation", invocation.tool_invocation_id, invocation.model_dump(mode="json"))
        return invocation

    def get_tool_invocation(self, tool_invocation_id: str) -> Optional[ToolInvocation]:
        with self._lock:
            return self.tool_invocations.get(tool_invocation_id)

    def add_trust_audit(self, audit: TrustAuditRecord) -> TrustAuditRecord:
        self._cache_trust_audit(audit)
        self.persistent_store.save_model(
            "trust_audit",
            audit.audit_record_id,
            audit,
            status="allowed" if audit.allowed else "blocked",
            workspace_id=audit.workspace_id,
            project_id=audit.project_id,
        )
        self._register_trust_audit_world(audit)
        if audit.run_id and audit.goal_id:
            try:
                record = self.add_record(
                    RecordCreateRequest(
                        run_id=audit.run_id,
                        goal_id=audit.goal_id,
                        record_type="trust_audit",
                        phase="act",
                        created_by="system",
                        visibility="internal",
                        content=audit.model_dump(mode="json"),
                        workspace_id=audit.workspace_id,
                        project_id=audit.project_id,
                        created_by_user_id=audit.created_by_user_id,
                    )
                )
                audit_entity = self.world_store.get_entity_by_external("trust_audit", audit.audit_record_id)
                record_entity = self.world_store.get_entity_by_external("record", record.record_id)
                if audit_entity is not None and record_entity is not None:
                    self.world_store.add_relation("produces_record", audit_entity.entity_id, record_entity.entity_id)
            except Exception:
                pass
        self.kernel.register_resource("trust_audit", audit.audit_record_id, audit.model_dump(mode="json"))
        self.kernel.emit("trust.audit", target_ref=audit.audit_record_id, payload={"allowed": audit.allowed, "risk_flags": audit.risk_flags})
        return audit

    def _cache_trust_audit(self, audit: TrustAuditRecord) -> None:
        with self._lock:
            self.trust_audits[audit.audit_record_id] = audit
            if audit.tool_invocation_id:
                ids = self.trust_audits_by_tool_invocation.setdefault(audit.tool_invocation_id, [])
                if audit.audit_record_id not in ids:
                    ids.append(audit.audit_record_id)

    def _register_trust_audit_world(self, audit: TrustAuditRecord) -> None:
        audit_entity = self.world_store.register_entity(
            "trust_audit",
            audit.audit_record_id,
            audit.action,
            state="allowed" if audit.allowed else "blocked",
            metadata=audit.model_dump(mode="json"),
        )
        if audit.tool_invocation_id:
            invocation_entity = self.world_store.get_entity_by_external("tool_invocation", audit.tool_invocation_id)
            if invocation_entity is not None:
                self.world_store.add_relation("audits", audit_entity.entity_id, invocation_entity.entity_id)
        if audit.run_id:
            self.world_store.add_relation_by_external("produces_record", "run", audit.run_id, "trust_audit", audit.audit_record_id)

    def list_trust_audits(self, workspace_id: Optional[str] = None, project_id: Optional[str] = None) -> List[TrustAuditRecord]:
        with self._lock:
            audits = list(self.trust_audits.values())
        if workspace_id is not None:
            audits = [item for item in audits if item.workspace_id == workspace_id]
        if project_id is not None:
            audits = [item for item in audits if item.project_id == project_id]
        return sorted(audits, key=lambda item: item.created_at)

    def list_trust_audits_for_tool_invocation(self, tool_invocation_id: str) -> List[TrustAuditRecord]:
        with self._lock:
            ids = list(self.trust_audits_by_tool_invocation.get(tool_invocation_id, []))
            audits = [self.trust_audits[item] for item in ids if item in self.trust_audits]
        return sorted(audits, key=lambda item: item.created_at)

    def get_approval(self, approval_id: str) -> Optional[ApprovalRequest]:
        with self._lock:
            return self.approvals.get(approval_id)

    def list_approvals(self, workspace_id: Optional[str] = None, project_id: Optional[str] = None) -> List[ApprovalRequest]:
        with self._lock:
            approvals = list(self.approvals.values())
        if workspace_id is not None:
            approvals = [item for item in approvals if item.workspace_id == workspace_id]
        if project_id is not None:
            approvals = [item for item in approvals if item.project_id == project_id]
        return sorted(approvals, key=lambda item: item.created_at)

    def add_checkpoint(self, checkpoint: RunCheckpoint) -> RunCheckpoint:
        with self._lock:
            self.checkpoints[checkpoint.checkpoint_id] = checkpoint
            ids = self.checkpoints_by_run.setdefault(checkpoint.run_id, [])
            if checkpoint.checkpoint_id not in ids:
                ids.append(checkpoint.checkpoint_id)
        self.persistent_store.save_model("run_checkpoint", checkpoint.checkpoint_id, checkpoint, status=checkpoint.phase, workspace_id=checkpoint.workspace_id, project_id=checkpoint.project_id)
        self.world_store.register_entity("run_checkpoint", checkpoint.checkpoint_id, checkpoint.phase, state="active", metadata=checkpoint.model_dump(mode="json"))
        self.world_store.add_relation_by_external("checkpoint_of", "run_checkpoint", checkpoint.checkpoint_id, "run", checkpoint.run_id)
        self.kernel.register_resource("run_checkpoint", checkpoint.checkpoint_id, checkpoint.model_dump(mode="json"))
        return checkpoint

    def list_checkpoints(self, run_id: str) -> List[RunCheckpoint]:
        with self._lock:
            ids = list(self.checkpoints_by_run.get(run_id, []))
            checkpoints = [self.checkpoints[item] for item in ids if item in self.checkpoints]
        return sorted(checkpoints, key=lambda item: item.created_at)

    def get_checkpoint(self, checkpoint_id: str) -> Optional[RunCheckpoint]:
        with self._lock:
            return self.checkpoints.get(checkpoint_id)

    def add_skill_execution(self, execution: SkillExecutionRun) -> SkillExecutionRun:
        with self._lock:
            self.skill_executions[execution.execution_id] = execution
            ids = self.skill_executions_by_skill.setdefault(execution.skill_id, [])
            if execution.execution_id not in ids:
                ids.append(execution.execution_id)
        self.persistent_store.save_model("skill_execution", execution.execution_id, execution, status=execution.status, workspace_id=execution.workspace_id, project_id=execution.project_id)
        self.world_store.register_entity("skill_execution", execution.execution_id, execution.skill_id, state=execution.status, metadata=execution.model_dump(mode="json"))
        self.world_store.add_relation_by_external("executes", "skill_execution", execution.execution_id, "skill", execution.skill_id)
        if execution.run_id:
            self.world_store.add_relation_by_external("produces_record", "skill_execution", execution.execution_id, "run", execution.run_id)
        self.kernel.register_resource("skill_execution", execution.execution_id, execution.model_dump(mode="json"))
        self.kernel.emit("skill_execution.updated", target_ref=execution.execution_id, payload={"status": execution.status})
        return execution

    def get_skill_execution(self, execution_id: str) -> Optional[SkillExecutionRun]:
        with self._lock:
            return self.skill_executions.get(execution_id)

    def list_skill_executions(self, skill_id: str) -> List[SkillExecutionRun]:
        with self._lock:
            ids = list(self.skill_executions_by_skill.get(skill_id, []))
            executions = [self.skill_executions[item] for item in ids if item in self.skill_executions]
        return sorted(executions, key=lambda item: item.created_at)

    def add_mcp_server(self, server: MCPServerRegistration) -> MCPServerRegistration:
        with self._lock:
            self.mcp_servers[server.server_id] = server
        self.persistent_store.save_model("mcp_server", server.server_id, server, status=server.status)
        self._register_mcp_server_world(server)
        self.kernel.register_resource("mcp_server", server.server_id, server.model_dump(mode="json"))
        self.kernel.emit("mcp_server.updated", target_ref=server.server_id, payload={"status": server.status})
        return server

    def get_mcp_server(self, server_id: str) -> Optional[MCPServerRegistration]:
        with self._lock:
            return self.mcp_servers.get(server_id)

    def list_mcp_servers(self) -> List[MCPServerRegistration]:
        with self._lock:
            servers = list(self.mcp_servers.values())
        return sorted(servers, key=lambda item: item.created_at)

    def add_mcp_session(self, session: MCPSession) -> MCPSession:
        with self._lock:
            self.mcp_sessions[session.session_id] = session
        self.persistent_store.save_model("mcp_session", session.session_id, session, status=session.status)
        self._register_mcp_session_world(session)
        self.kernel.register_resource("mcp_session", session.session_id, session.model_dump(mode="json"))
        self.kernel.emit("mcp_session.updated", target_ref=session.session_id, payload={"status": session.status})
        return session

    def get_mcp_session(self, session_id: str) -> Optional[MCPSession]:
        with self._lock:
            return self.mcp_sessions.get(session_id)

    def list_mcp_sessions(self, server_id: Optional[str] = None) -> List[MCPSession]:
        with self._lock:
            sessions = list(self.mcp_sessions.values())
        if server_id is not None:
            sessions = [item for item in sessions if item.server_id == server_id]
        return sorted(sessions, key=lambda item: item.created_at)

    def add_a2a_agent_card(self, imported_card: A2AAgentCardImport) -> A2AAgentCardImport:
        key = imported_card.card.name
        with self._lock:
            self.a2a_agent_cards[key] = imported_card
        self.persistent_store.save_model("a2a_agent_card", key, imported_card, status="active")
        self._register_a2a_agent_card_world(imported_card)
        self.kernel.register_resource("a2a_agent_card", key, imported_card.model_dump(mode="json"))
        self.kernel.emit("a2a_agent_card.imported", target_ref=key)
        return imported_card

    def list_a2a_agent_cards(self) -> List[A2AAgentCardImport]:
        with self._lock:
            cards = list(self.a2a_agent_cards.values())
        return sorted(cards, key=lambda item: item.card.name)

    def add_a2a_task(self, task: A2ATask) -> A2ATask:
        with self._lock:
            self.a2a_tasks[task.task_id] = task
        self.persistent_store.save_model("a2a_task", task.task_id, task, status=task.status)
        self._register_a2a_task_world(task)
        self.kernel.register_resource("a2a_task", task.task_id, task.model_dump(mode="json"))
        self.kernel.emit("a2a_task.updated", target_ref=task.task_id, payload={"status": task.status})
        return task

    def get_a2a_task(self, task_id: str) -> Optional[A2ATask]:
        with self._lock:
            return self.a2a_tasks.get(task_id)

    def list_a2a_tasks(self) -> List[A2ATask]:
        with self._lock:
            tasks = list(self.a2a_tasks.values())
        return sorted(tasks, key=lambda item: item.created_at)

    def add_a2a_task_event(self, event: A2ATaskEvent) -> A2ATaskEvent:
        with self._lock:
            events = self.a2a_task_events_by_task.setdefault(event.task_id, [])
            if all(item.event_id != event.event_id for item in events):
                events.append(event)
        self.persistent_store.save_model("a2a_task_event", event.event_id, event, status=event.status or event.event_type)
        self._register_a2a_task_event_world(event)
        self.kernel.register_resource("a2a_task_event", event.event_id, event.model_dump(mode="json"))
        self.kernel.emit("a2a_task.event", target_ref=event.task_id, payload={"event_id": event.event_id, "status": event.status})
        return event

    def list_a2a_task_events(self, task_id: str) -> List[A2ATaskEvent]:
        with self._lock:
            events = list(self.a2a_task_events_by_task.get(task_id, []))
        return sorted(events, key=lambda item: item.created_at)

    def add_adapter_binding(self, binding: AdapterBinding) -> AdapterBinding:
        with self._lock:
            self.adapter_bindings[binding.adapter_id] = binding
        self.persistent_store.save_model("adapter_binding", binding.binding_id, binding, status=binding.status)
        self._register_adapter_binding_world(binding)
        self.kernel.register_resource("adapter_binding", binding.binding_id, binding.model_dump(mode="json"))
        self.kernel.emit("adapter_binding.updated", target_ref=binding.adapter_id, payload={"status": binding.status})
        return binding

    def get_adapter_binding(self, adapter_id: str) -> Optional[AdapterBinding]:
        with self._lock:
            return self.adapter_bindings.get(adapter_id)

    def _register_mcp_server_world(self, server: MCPServerRegistration) -> None:
        entity = self.world_store.register_entity(
            "mcp_server",
            server.server_id,
            server.name,
            state=server.status,
            metadata=server.model_dump(mode="json"),
        )
        for tool in server.tools:
            tool_entity = self.world_store.register_entity(
                "tool",
                "%s:%s" % (server.server_id, tool.name),
                tool.name,
                state=tool.permission_level,
                metadata={"protocol": "mcp", "server_id": server.server_id, **tool.model_dump(mode="json")},
            )
            self.world_store.add_relation("contains", entity.entity_id, tool_entity.entity_id)

    def _register_mcp_session_world(self, session: MCPSession) -> None:
        self.world_store.register_entity(
            "mcp_session",
            session.session_id,
            session.server_id,
            state=session.status,
            metadata=session.model_dump(mode="json"),
        )
        self.world_store.add_relation_by_external("connects", "mcp_session", session.session_id, "mcp_server", session.server_id)

    def _register_a2a_agent_card_world(self, imported_card: A2AAgentCardImport) -> None:
        self.world_store.register_entity(
            "a2a_agent_card",
            imported_card.card.name,
            imported_card.card.name,
            state="active",
            metadata=imported_card.model_dump(mode="json"),
        )
        self.world_store.register_entity(
            "agent",
            imported_card.card.name,
            imported_card.card.name,
            state="imported",
            metadata={"protocol": "a2a", **imported_card.card.model_dump(mode="json")},
        )

    def _register_a2a_task_world(self, task: A2ATask) -> None:
        self.world_store.register_entity(
            "a2a_task",
            task.task_id,
            task.external_agent,
            state=task.status,
            metadata=task.model_dump(mode="json"),
        )
        self.world_store.add_relation_by_external("targets", "agent", task.external_agent, "a2a_task", task.task_id)
        if task.run_id:
            self.world_store.add_relation_by_external("derived_from", "a2a_task", task.task_id, "run", task.run_id)

    def _register_a2a_task_event_world(self, event: A2ATaskEvent) -> None:
        self.world_store.register_entity(
            "a2a_task_event",
            event.event_id,
            event.event_type,
            state=event.status or "event",
            metadata=event.model_dump(mode="json"),
        )
        self.world_store.add_relation_by_external("emits_event", "a2a_task", event.task_id, "a2a_task_event", event.event_id)

    def _register_adapter_binding_world(self, binding: AdapterBinding) -> None:
        self.world_store.register_entity(
            "adapter_binding",
            binding.binding_id,
            binding.adapter_id,
            state=binding.status,
            metadata=binding.model_dump(mode="json"),
        )
        self.world_store.add_relation_by_external("binds_adapter", "adapter_binding", binding.binding_id, "agent", binding.adapter_id)


_state_lock = RLock()
_default_state: Optional[AppState] = None


def get_default_state() -> AppState:
    """Open the local stores once, when the application actually needs them."""
    global _default_state
    with _state_lock:
        if _default_state is None:
            _default_state = AppState()
        return _default_state


def __getattr__(name: str):
    # Older command-line tools explicitly import this name to open their stores.
    if name == "app_state":
        return get_default_state()
    raise AttributeError(name)
