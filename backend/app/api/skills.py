import hashlib
import json
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, HTTPException

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.api.dependencies import get_loop_engine, get_state
from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.evals.skill_evaluator import SkillEvaluator
from backend.app.schemas.approval import ApprovalRequest
from backend.app.schemas.record import Record, RecordCreateRequest, RecordType
from backend.app.schemas.run import LoopRun
from backend.app.schemas.skill import (
    SkillEvalRun,
    SkillEvalRunCreateRequest,
    SkillExportPackage,
    SkillFromRunRequest,
    SkillFromRunsRequest,
    SkillImportRequest,
    SkillExecutionRequest,
    SkillExecutionResult,
    SkillExecutionRun,
    SkillPackage,
    SkillRollbackRequest,
    SkillStep,
    SkillVerifyRequest,
    SkillVersion,
    SkillVersionCreateRequest,
)

router = APIRouter(prefix="/api/skills", tags=["skills"])


@router.get("", response_model=list[SkillPackage])
async def list_skills() -> list[SkillPackage]:
    return get_state().skill_store.list()


@router.post("/from-run", response_model=SkillPackage)
async def create_skill_from_run(request: SkillFromRunRequest) -> SkillPackage:
    return _create_skill_from_runs([request.run_id], request.name, request.description)


@router.post("/from-runs", response_model=SkillPackage)
async def create_skill_from_runs(request: SkillFromRunsRequest) -> SkillPackage:
    if not request.run_ids:
        raise HTTPException(status_code=400, detail="run_ids must not be empty")
    return _create_skill_from_runs(request.run_ids, request.name, request.description)


@router.post("/import", response_model=SkillPackage)
async def import_skill(request: SkillImportRequest) -> SkillPackage:
    state = get_state()
    package = request.package
    expected_checksum = _package_checksum(package)
    if package.checksum != expected_checksum:
        raise HTTPException(status_code=400, detail="skill package checksum mismatch")

    imported = package.skill.model_copy(deep=True)
    original_skill_id = imported.skill_id
    imported.skill_id = _new_imported_skill_id(original_skill_id)
    imported.status = "draft"
    imported.current_version_id = None
    missing_tools = sorted(tool for tool in imported.required_tools if tool not in state.tool_specs)
    imported.compatibility = {
        **imported.compatibility,
        "import_status": "degraded_import" if missing_tools else "imported",
        "missing_tools": missing_tools,
        "original_skill_id": original_skill_id,
        "imported_package_version_count": len(package.versions),
    }
    imported.metadata = {
        **imported.metadata,
        "imported_from_skill_id": original_skill_id,
        "imported_status_downgraded_to": "draft",
    }

    created = state.skill_store.add(imported)
    lifecycle = _create_lifecycle_run("skill_import", created.skill_id)
    created.metadata = {**created.metadata, "last_lifecycle_run_id": lifecycle.run_id}
    version = _create_skill_version(created, "imported", "Imported from SkillExportPackage")
    created.current_version_id = version.skill_version_id
    state.skill_store.update(created)
    state.skill_store.add_version(version)
    _register_skill_entities(created, lifecycle.run_id, lifecycle.goal_id)
    _register_skill_version_entity(version, lifecycle.run_id, lifecycle.goal_id)
    _add_skill_lifecycle_record(
        lifecycle,
        created,
        "skill_import",
        {
            "action": "skill_import",
            "skill_id": created.skill_id,
            "original_skill_id": original_skill_id,
            "checksum": package.checksum,
            "missing_tools": missing_tools,
        },
    )
    _add_skill_lifecycle_record(
        lifecycle,
        created,
        "skill_version",
        {"action": "skill_version", "skill_version_id": version.skill_version_id, "version": version.version},
    )
    _link_lifecycle_run_to_skill(lifecycle.run_id, created.skill_id, "imports")
    state.kernel.register_resource("skill", created.skill_id, created.model_dump(mode="json"))
    state.kernel.emit("skill.imported", target_ref=created.skill_id, payload={"original_skill_id": original_skill_id})
    return created


@router.get("/{skill_id}", response_model=SkillPackage)
async def get_skill(skill_id: str) -> SkillPackage:
    return _get_skill_or_404(skill_id)


@router.post("/{skill_id}/execute", response_model=SkillExecutionResult)
async def execute_skill(skill_id: str, request: SkillExecutionRequest = SkillExecutionRequest()) -> SkillExecutionResult:
    state = get_state()
    skill = _get_skill_or_404(skill_id)
    if skill.status != "verified":
        raise HTTPException(status_code=400, detail="only verified skills can be executed")
    missing_tools = [tool_name for tool_name in skill.required_tools if tool_name not in state.tool_specs]
    if missing_tools:
        raise HTTPException(status_code=400, detail="missing required tools: %s" % ", ".join(sorted(missing_tools)))
    dangerous_tools = [
        tool_name for tool_name in skill.required_tools
        if state.tool_specs[tool_name].permission_level == "dangerous"
    ]
    if dangerous_tools:
        raise HTTPException(status_code=400, detail="dangerous tools are blocked: %s" % ", ".join(sorted(dangerous_tools)))

    goal = _goal_for_skill_execution(skill, request)
    state.add_goal(goal)
    run = LoopRun(
        goal_id=goal.goal_id,
        status="pending",
        max_iterations=request.max_iterations,
        metadata={"source": "skill_execution", "skill_id": skill.skill_id},
        workspace_id=skill.workspace_id,
        project_id=skill.project_id,
        created_by_user_id=skill.created_by_user_id,
    )
    state.add_run(run)

    restricted_tools = [
        tool_name for tool_name in skill.required_tools
        if state.tool_specs[tool_name].permission_level == "restricted"
    ]
    if restricted_tools:
        run.status = "waiting_for_human"
        run.human_approval_required = True
        run.updated_at = utc_now()
        state.add_run(run)
        execution = SkillExecutionRun(
            skill_id=skill.skill_id,
            run_id=run.run_id,
            status="waiting_for_human",
            result_summary="Skill execution requires human approval for restricted tools.",
            workspace_id=skill.workspace_id,
            project_id=skill.project_id,
            created_by_user_id=skill.created_by_user_id,
        )
        approvals = []
        for tool_name in restricted_tools:
            approval = ApprovalRequest(
                run_id=run.run_id,
                goal_id=goal.goal_id,
                action_type="restricted_tool",
                action_ref=tool_name,
                reason="Skill execution requires restricted tool approval.",
                requested_by="skill_executor",
                metadata={"skill_id": skill.skill_id, "skill_execution_id": execution.execution_id},
                workspace_id=skill.workspace_id,
                project_id=skill.project_id,
                created_by_user_id=skill.created_by_user_id,
            )
            state.add_approval(approval)
            approvals.append(approval.approval_id)
        execution.approval_ids = approvals
        _add_skill_lifecycle_record(
            run,
            skill,
            "skill_execution",
            {
                "action": "skill_execution_waiting_for_human",
                "execution_id": execution.execution_id,
                "approval_ids": approvals,
                "restricted_tools": restricted_tools,
            },
        )
        execution.record_ids = [record.record_id for record in state.record_store.list_by_run(run.run_id)]
        state.add_skill_execution(execution)
        _link_skill_execution(execution, skill)
        return _execution_result(execution)

    run.status = "running"
    state.add_run(run)
    completed_run, trace = await get_loop_engine(state).run(goal, run)
    state.add_run(completed_run)
    if trace is not None:
        state.add_trace(trace)
    execution = SkillExecutionRun(
        skill_id=skill.skill_id,
        run_id=completed_run.run_id,
        status="completed" if completed_run.status == "completed" else "failed",
        result_summary=completed_run.final_answer or "",
        trace_id=trace.trace_id if trace else None,
        record_ids=[record.record_id for record in state.record_store.list_by_run(completed_run.run_id)],
        workspace_id=skill.workspace_id,
        project_id=skill.project_id,
        created_by_user_id=skill.created_by_user_id,
    )
    _add_skill_lifecycle_record(
        completed_run,
        skill,
        "skill_execution",
        {
            "action": "skill_execution",
            "execution_id": execution.execution_id,
            "status": execution.status,
            "trace_id": execution.trace_id,
        },
    )
    execution.record_ids = [record.record_id for record in state.record_store.list_by_run(completed_run.run_id)]
    state.add_skill_execution(execution)
    _link_skill_execution(execution, skill)
    return _execution_result(execution)


@router.get("/{skill_id}/executions", response_model=list[SkillExecutionRun])
async def list_skill_executions(skill_id: str) -> list[SkillExecutionRun]:
    _get_skill_or_404(skill_id)
    return get_state().list_skill_executions(skill_id)


@router.get("/{skill_id}/versions", response_model=list[SkillVersion])
async def list_skill_versions(skill_id: str) -> list[SkillVersion]:
    _get_skill_or_404(skill_id)
    return get_state().skill_store.list_versions(skill_id)


@router.post("/{skill_id}/versions", response_model=SkillVersion)
async def create_skill_version(skill_id: str, request: SkillVersionCreateRequest) -> SkillVersion:
    state = get_state()
    skill = _get_skill_or_404(skill_id)
    updated = _apply_skill_updates(skill, request.updates)
    updated.version = request.version or _bump_patch_version(skill.version)
    updated.status = "draft"
    lifecycle = _create_lifecycle_run("skill_version", skill.skill_id)
    updated.metadata = {**updated.metadata, "last_lifecycle_run_id": lifecycle.run_id}
    version = _create_skill_version(updated, "updated", request.reason or "Manual skill version update")
    updated.current_version_id = version.skill_version_id
    state.skill_store.update(updated)
    state.skill_store.add_version(version)
    _register_skill_entities(updated, lifecycle.run_id, lifecycle.goal_id)
    _register_skill_version_entity(version, lifecycle.run_id, lifecycle.goal_id)
    _add_skill_lifecycle_record(
        lifecycle,
        updated,
        "skill_version",
        {
            "action": "skill_version",
            "skill_version_id": version.skill_version_id,
            "version": version.version,
            "reason": request.reason,
            "updates": request.updates,
        },
    )
    _link_lifecycle_run_to_skill(lifecycle.run_id, updated.skill_id, "targets")
    state.kernel.emit("skill.version.created", target_ref=updated.skill_id, payload={"skill_version_id": version.skill_version_id})
    return version


@router.post("/{skill_id}/eval-runs", response_model=SkillEvalRun)
async def create_skill_eval_run(skill_id: str, request: SkillEvalRunCreateRequest) -> SkillEvalRun:
    state = get_state()
    skill = _get_skill_or_404(skill_id)
    eval_case_ids = request.eval_case_ids or skill.eval_cases
    result = SkillEvaluator(state).evaluate(skill, eval_case_ids)
    lifecycle = _create_lifecycle_run("skill_eval", skill.skill_id)
    eval_run = SkillEvalRun(
        skill_id=skill.skill_id,
        skill_version_id=skill.current_version_id,
        eval_case_ids=eval_case_ids,
        result=result,
        lifecycle_run_id=lifecycle.run_id,
        metadata={"source": "phase4_skill_evaluator"},
    )
    state.skill_store.add_eval_run(eval_run)
    _register_skill_entities(skill, lifecycle.run_id, lifecycle.goal_id)
    _register_skill_eval_entity(eval_run, lifecycle.run_id, lifecycle.goal_id)
    _add_skill_lifecycle_record(
        lifecycle,
        skill,
        "skill_eval",
        {
            "action": "skill_eval",
            "skill_eval_run_id": eval_run.skill_eval_run_id,
            "skill_version_id": skill.current_version_id,
            "eval_result": result.model_dump(mode="json"),
        },
    )
    _link_lifecycle_run_to_skill(lifecycle.run_id, skill.skill_id, "targets")
    _link_eval_run_to_skill(eval_run, skill)
    state.kernel.emit("skill.eval.completed", target_ref=skill.skill_id, payload={"passed": result.passed, "score": result.score})
    return eval_run


@router.get("/{skill_id}/eval-runs", response_model=list[SkillEvalRun])
async def list_skill_eval_runs(skill_id: str) -> list[SkillEvalRun]:
    _get_skill_or_404(skill_id)
    return get_state().skill_store.list_eval_runs(skill_id)


@router.post("/{skill_id}/verify", response_model=SkillPackage)
async def verify_skill(skill_id: str, request: SkillVerifyRequest = SkillVerifyRequest()) -> SkillPackage:
    state = get_state()
    skill = _get_skill_or_404(skill_id)
    latest_eval = state.skill_store.latest_eval_run(skill.skill_id)
    if latest_eval is None:
        raise HTTPException(status_code=400, detail="skill has no eval run")
    if not latest_eval.result.passed or latest_eval.result.score < request.min_score:
        raise HTTPException(status_code=400, detail="latest skill eval did not pass verification threshold")

    skill.status = "verified"
    skill.version = _bump_patch_version(skill.version)
    lifecycle = _create_lifecycle_run("skill_verify", skill.skill_id)
    skill.metadata = {**skill.metadata, "last_lifecycle_run_id": lifecycle.run_id}
    version = _create_skill_version(skill, "verified", "Verified after passing SkillEvalRun")
    skill.current_version_id = version.skill_version_id
    state.skill_store.update(skill)
    state.skill_store.add_version(version)
    _register_skill_entities(skill, lifecycle.run_id, lifecycle.goal_id)
    _register_skill_version_entity(version, lifecycle.run_id, lifecycle.goal_id)
    _add_skill_lifecycle_record(
        lifecycle,
        skill,
        "skill_version",
        {
            "action": "skill_verify",
            "skill_version_id": version.skill_version_id,
            "skill_eval_run_id": latest_eval.skill_eval_run_id,
            "min_score": request.min_score,
        },
    )
    _link_lifecycle_run_to_skill(lifecycle.run_id, skill.skill_id, "targets")
    state.kernel.emit("skill.verified", target_ref=skill.skill_id, payload={"skill_version_id": version.skill_version_id})
    return skill


@router.post("/{skill_id}/rollback", response_model=SkillPackage)
async def rollback_skill(skill_id: str, request: SkillRollbackRequest) -> SkillPackage:
    state = get_state()
    skill = _get_skill_or_404(skill_id)
    target_version = state.skill_store.get_version(request.skill_version_id)
    if target_version is None or target_version.skill_id != skill.skill_id:
        raise HTTPException(status_code=404, detail="skill version not found")

    restored = target_version.snapshot.model_copy(deep=True)
    restored.current_version_id = target_version.skill_version_id
    lifecycle = _create_lifecycle_run("skill_rollback", restored.skill_id)
    restored.metadata = {**restored.metadata, "last_lifecycle_run_id": lifecycle.run_id}
    state.skill_store.update(restored)
    _register_skill_entities(restored, lifecycle.run_id, lifecycle.goal_id)
    _add_skill_lifecycle_record(
        lifecycle,
        restored,
        "skill_rollback",
        {
            "action": "skill_rollback",
            "rollback_to_version_id": target_version.skill_version_id,
            "version": target_version.version,
            "reason": request.reason,
        },
    )
    _link_lifecycle_run_to_skill(lifecycle.run_id, restored.skill_id, "targets")
    _link_skill_to_version(restored.skill_id, target_version.skill_version_id, "rollback_to")
    state.kernel.emit("skill.rollback", target_ref=restored.skill_id, payload={"skill_version_id": target_version.skill_version_id})
    return restored


@router.post("/{skill_id}/export", response_model=SkillExportPackage)
async def export_skill(skill_id: str) -> SkillExportPackage:
    state = get_state()
    skill = _get_skill_or_404(skill_id)
    lifecycle = _create_lifecycle_run("skill_export", skill.skill_id)
    package = SkillExportPackage(
        skill=skill,
        versions=state.skill_store.list_versions(skill.skill_id),
        eval_runs=state.skill_store.list_eval_runs(skill.skill_id),
        eval_cases=[case.model_dump(mode="json") for case in state.eval_cases if case.eval_case_id in skill.eval_cases],
        provenance_summary={
            "source_run_ids": skill.source_run_ids,
            "source_record_ids": skill.source_record_ids,
            "source_claim_ids": skill.source_claim_ids,
            "source_evidence_ids": skill.source_evidence_ids,
            "private_document_text_included": False,
            "lifecycle_run_id": lifecycle.run_id,
        },
    )
    package.checksum = _package_checksum(package)
    _register_skill_entities(skill, lifecycle.run_id, lifecycle.goal_id)
    _add_skill_lifecycle_record(
        lifecycle,
        skill,
        "skill_export",
        {
            "action": "skill_export",
            "checksum": package.checksum,
            "version_count": len(package.versions),
            "eval_run_count": len(package.eval_runs),
        },
    )
    _link_lifecycle_run_to_skill(lifecycle.run_id, skill.skill_id, "exports")
    state.kernel.emit("skill.exported", target_ref=skill.skill_id, payload={"checksum": package.checksum})
    return package


def _create_skill_from_runs(run_ids: List[str], name: str = "", description: str = "") -> SkillPackage:
    state = get_state()
    runs = []
    for run_id in run_ids:
        run = state.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found: %s" % run_id)
        if run.status != "completed":
            raise HTTPException(status_code=400, detail="only completed runs can become skill drafts")
        runs.append(run)

    goals = [state.get_goal(run.goal_id) for run in runs]
    records = [record for run in runs for record in state.record_store.list_by_run(run.run_id)]
    context_packets = [state.get_context_packet_for_run(run.run_id) for run in runs]
    claims = [claim for run in runs for claim in state.world_store.list_claims(run_id=run.run_id)]
    evidence_items = [item for run in runs for item in state.world_store.list_evidence(run_id=run.run_id)]

    required_tools = sorted({
        str(record.content.get("tool_name"))
        for record in records
        if record.record_type == "tool_invocation" and record.content.get("tool_name")
    })
    required_context = sorted({
        source.source_type
        for packet in context_packets
        if packet is not None
        for source in packet.sources
    })
    failure_modes = [
        str(record.content.get("failure_reason"))
        for record in records
        if record.record_type == "failure" and record.content.get("failure_reason")
    ]
    steps = [
        SkillStep(
            order=index + 1,
            name="%s:%s" % (record.phase, record.record_type),
            record_type=record.record_type,
            phase=record.phase,
            description="Derived from record %s" % record.record_id,
        )
        for index, record in enumerate(records)
        if record.record_type in {
            "goal",
            "retrieval",
            "context",
            "tool_invocation",
            "model_invocation",
            "evidence",
            "verification",
            "decision",
        }
    ]
    primary_goal = goals[0]
    primary_run = runs[0]
    skill = SkillPackage(
        name=name or (primary_goal.user_intent[:80] if primary_goal else "Wenda OS run skill"),
        description=description or "Draft skill extracted from successful Wenda OS run.",
        created_from_runs=[run.run_id for run in runs],
        source_run_ids=[run.run_id for run in runs],
        source_record_ids=[record.record_id for record in records],
        source_claim_ids=[claim.claim_id for claim in claims],
        source_evidence_ids=[item.evidence_id for item in evidence_items],
        applicable_when=primary_goal.success_criteria if primary_goal else [],
        steps=steps,
        required_tools=required_tools,
        required_context=required_context,
        required_capabilities=sorted({
            state.tool_specs[tool_name].capability
            for tool_name in required_tools
            if tool_name in state.tool_specs
        }),
        eval_cases=[case.eval_case_id for case in state.eval_cases],
        failure_modes=failure_modes,
        compatibility={
            "source": "internal_or_imported_run",
            "external_source": any(run.metadata.get("source") == "external_adapter" for run in runs),
        },
        provenance={
            "source_run_ids": [run.run_id for run in runs],
            "source_record_ids": [record.record_id for record in records],
            "source_claim_ids": [claim.claim_id for claim in claims],
            "source_evidence_ids": [item.evidence_id for item in evidence_items],
            "private_document_text_included": False,
        },
        metadata={
            "goal_ids": [run.goal_id for run in runs],
            "record_count": len(records),
            "context_packet_ids": [packet.context_packet_id for packet in context_packets if packet is not None],
        },
        workspace_id=primary_run.workspace_id,
        project_id=primary_run.project_id,
        created_by_user_id=primary_run.created_by_user_id,
    )
    created = state.skill_store.add(skill)
    version = _create_skill_version(created, "created", "Initial draft from completed run")
    created.current_version_id = version.skill_version_id
    state.skill_store.update(created)
    state.skill_store.add_version(version)

    source_run = primary_run
    _register_skill_entities(created, source_run.run_id, source_run.goal_id)
    _register_skill_version_entity(version, source_run.run_id, source_run.goal_id)
    _add_skill_lifecycle_record(
        source_run,
        created,
        "skill_generation",
        {
            "action": "skill_generation",
            "skill_id": created.skill_id,
            "source_run_ids": created.source_run_ids,
            "source_record_ids": created.source_record_ids,
            "source_claim_ids": created.source_claim_ids,
            "source_evidence_ids": created.source_evidence_ids,
        },
    )
    _add_skill_lifecycle_record(
        source_run,
        created,
        "skill_version",
        {"action": "skill_version", "skill_version_id": version.skill_version_id, "version": version.version},
    )
    _link_skill_to_runs(created, [run.run_id for run in runs])
    _link_skill_to_version(created.skill_id, version.skill_version_id, "version_of")
    state.kernel.register_resource("skill", created.skill_id, created.model_dump(mode="json"))
    state.kernel.emit("skill.generated", target_ref=created.skill_id, payload={"source_run_ids": created.source_run_ids})
    return created


def _get_skill_or_404(skill_id: str) -> SkillPackage:
    skill = get_state().skill_store.get(skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="skill not found")
    return skill


def _create_lifecycle_run(action: str, skill_id: str) -> LoopRun:
    state = get_state()
    goal = GoalCompiler().compile("Wenda OS Skill lifecycle: %s" % action, [])
    goal.metadata.update({"source": "skill_lifecycle", "action": action, "skill_id": skill_id})
    state.add_goal(goal)
    run = LoopRun(
        goal_id=goal.goal_id,
        status="completed",
        current_phase="decide",
        iteration=1,
        final_answer="Skill lifecycle action completed: %s" % action,
        metadata={"source": "skill_lifecycle", "action": action, "skill_id": skill_id},
    )
    state.add_run(run)
    return run


def _create_skill_version(skill: SkillPackage, action: str, reason: str) -> SkillVersion:
    version = SkillVersion(
        skill_id=skill.skill_id,
        version=skill.version,
        action=action,  # type: ignore[arg-type]
        snapshot=skill.model_copy(deep=True),
        reason=reason,
        created_from_version_id=skill.current_version_id,
    )
    snapshot = skill.model_copy(deep=True)
    snapshot.current_version_id = version.skill_version_id
    version.snapshot = snapshot
    return version


def _apply_skill_updates(skill: SkillPackage, updates: Dict[str, Any]) -> SkillPackage:
    allowed_fields = {
        "name",
        "description",
        "applicable_when",
        "steps",
        "required_tools",
        "required_context",
        "eval_cases",
        "failure_modes",
        "required_capabilities",
        "compatibility",
        "provenance",
        "metadata",
    }
    unknown_fields = sorted(set(updates) - allowed_fields)
    if unknown_fields:
        raise HTTPException(status_code=400, detail="unsupported skill update fields: %s" % ", ".join(unknown_fields))
    return skill.model_copy(update=updates, deep=True)


def _add_skill_lifecycle_record(
    run: LoopRun,
    skill: SkillPackage,
    record_type: RecordType,
    content: Dict[str, Any],
) -> Record:
    state = get_state()
    return state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=run.goal_id,
            record_type=record_type,
            phase="external",
            created_by="system",
            visibility="internal",
            content={"skill_id": skill.skill_id, **content},
            world_entity_refs=[skill.skill_id],
        )
    )


def _register_skill_entities(skill: SkillPackage, run_id: Optional[str] = None, goal_id: Optional[str] = None) -> None:
    metadata = skill.model_dump(mode="json")
    if run_id:
        metadata["run_id"] = run_id
    if goal_id:
        metadata["goal_id"] = goal_id
    get_state().world_store.register_entity(
        "skill",
        skill.skill_id,
        skill.name,
        state=skill.status,
        metadata=metadata,
    )


def _register_skill_version_entity(version: SkillVersion, run_id: Optional[str] = None, goal_id: Optional[str] = None) -> None:
    state = get_state()
    metadata = version.model_dump(mode="json")
    if run_id:
        metadata["run_id"] = run_id
    if goal_id:
        metadata["goal_id"] = goal_id
    state.world_store.register_entity(
        "skill_version",
        version.skill_version_id,
        "%s@%s" % (version.skill_id, version.version),
        state=version.action,
        metadata=metadata,
    )
    _link_skill_to_version(version.skill_id, version.skill_version_id, "version_of")


def _register_skill_eval_entity(eval_run: SkillEvalRun, run_id: Optional[str] = None, goal_id: Optional[str] = None) -> None:
    state = get_state()
    metadata = eval_run.model_dump(mode="json")
    if run_id:
        metadata["run_id"] = run_id
    if goal_id:
        metadata["goal_id"] = goal_id
    state.world_store.register_entity(
        "skill_eval_run",
        eval_run.skill_eval_run_id,
        "Skill eval %s" % eval_run.skill_eval_run_id,
        state="passed" if eval_run.result.passed else "failed",
        metadata=metadata,
    )


def _link_skill_to_runs(skill: SkillPackage, run_ids: Iterable[str]) -> None:
    state = get_state()
    skill_entity = state.world_store.get_entity_by_external("skill", skill.skill_id)
    if skill_entity is None:
        return
    for run_id in run_ids:
        run_entity = state.world_store.get_entity_by_external("run", run_id)
        if run_entity is not None:
            state.world_store.add_relation("derived_from", skill_entity.entity_id, run_entity.entity_id)


def _link_skill_to_version(skill_id: str, skill_version_id: str, relation_type: str) -> None:
    state = get_state()
    skill_entity = state.world_store.get_entity_by_external("skill", skill_id)
    version_entity = state.world_store.get_entity_by_external("skill_version", skill_version_id)
    if skill_entity is not None and version_entity is not None:
        state.world_store.add_relation(relation_type, version_entity.entity_id, skill_entity.entity_id)  # type: ignore[arg-type]


def _link_eval_run_to_skill(eval_run: SkillEvalRun, skill: SkillPackage) -> None:
    state = get_state()
    eval_entity = state.world_store.get_entity_by_external("skill_eval_run", eval_run.skill_eval_run_id)
    skill_entity = state.world_store.get_entity_by_external("skill", skill.skill_id)
    if eval_entity is not None and skill_entity is not None:
        state.world_store.add_relation("evaluates", eval_entity.entity_id, skill_entity.entity_id)
    if eval_run.skill_version_id:
        version_entity = state.world_store.get_entity_by_external("skill_version", eval_run.skill_version_id)
        if eval_entity is not None and version_entity is not None:
            state.world_store.add_relation("evaluates", eval_entity.entity_id, version_entity.entity_id)
    for eval_case_id in eval_run.eval_case_ids:
        eval_case_entity = state.world_store.get_entity_by_external("eval_case", eval_case_id)
        if eval_case_entity is not None and skill_entity is not None:
            state.world_store.add_relation("verifies", eval_case_entity.entity_id, skill_entity.entity_id)


def _link_lifecycle_run_to_skill(run_id: str, skill_id: str, relation_type: str) -> None:
    state = get_state()
    run_entity = state.world_store.get_entity_by_external("run", run_id)
    skill_entity = state.world_store.get_entity_by_external("skill", skill_id)
    if run_entity is not None and skill_entity is not None:
        state.world_store.add_relation(relation_type, run_entity.entity_id, skill_entity.entity_id)  # type: ignore[arg-type]


def _goal_for_skill_execution(skill: SkillPackage, request: SkillExecutionRequest):
    state = get_state()
    knowledge_base_ids = []
    for run_id in skill.source_run_ids or skill.created_from_runs:
        source_run = state.get_run(run_id)
        if source_run is None:
            continue
        source_goal = state.get_goal(source_run.goal_id)
        if source_goal is None:
            continue
        for kb_id in source_goal.metadata.get("knowledge_base_ids", []):
            if kb_id not in knowledge_base_ids:
                knowledge_base_ids.append(kb_id)
    raw_goal = request.goal or "Execute verified Wenda OS skill: %s" % skill.name
    goal = GoalCompiler().compile(raw_goal, knowledge_base_ids or ["kb_default"])
    goal.workspace_id = skill.workspace_id
    goal.project_id = skill.project_id
    goal.created_by_user_id = skill.created_by_user_id
    goal.metadata.update(
        {
            "source": "skill_execution",
            "skill_id": skill.skill_id,
            "skill_version_id": skill.current_version_id,
            "knowledge_base_ids": knowledge_base_ids or ["kb_default"],
        }
    )
    return goal


def _link_skill_execution(execution: SkillExecutionRun, skill: SkillPackage) -> None:
    state = get_state()
    execution_entity = state.world_store.get_entity_by_external("skill_execution", execution.execution_id)
    skill_entity = state.world_store.get_entity_by_external("skill", skill.skill_id)
    if execution_entity is not None and skill_entity is not None:
        state.world_store.add_relation("executes", execution_entity.entity_id, skill_entity.entity_id)
    if execution.run_id:
        run_entity = state.world_store.get_entity_by_external("run", execution.run_id)
        if execution_entity is not None and run_entity is not None:
            state.world_store.add_relation("produces_record", execution_entity.entity_id, run_entity.entity_id)
            if skill_entity is not None:
                state.world_store.add_relation("derived_from", run_entity.entity_id, skill_entity.entity_id)


def _execution_result(execution: SkillExecutionRun) -> SkillExecutionResult:
    return SkillExecutionResult(
        execution_id=execution.execution_id,
        skill_id=execution.skill_id,
        run_id=execution.run_id,
        status=execution.status,
        approval_ids=execution.approval_ids,
        result_summary=execution.result_summary,
        trace_id=execution.trace_id,
        record_ids=execution.record_ids,
    )


def _bump_patch_version(version: str) -> str:
    parts = version.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return "0.1.1"
    major, minor, patch = (int(part) for part in parts)
    return "%d.%d.%d" % (major, minor, patch + 1)


def _package_checksum(package: SkillExportPackage) -> str:
    payload = package.model_dump(mode="json", exclude={"checksum"})
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _new_imported_skill_id(original_skill_id: str) -> str:
    base = "imported_%s" % original_skill_id
    existing = get_state().skill_store.get(base)
    if existing is None:
        return base
    return new_id("skill_import")
