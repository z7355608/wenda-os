from fastapi import APIRouter, Header, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.core.time import utc_now
from backend.app.schemas.approval import ApprovalDecision, ApprovalRequest
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID
from backend.app.schemas.record import RecordCreateRequest

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalRequest])
async def list_approvals(
    x_wenda_workspace: str = Header(DEFAULT_WORKSPACE_ID, alias="X-Wenda-Workspace"),
    x_wenda_project: str = Header(DEFAULT_PROJECT_ID, alias="X-Wenda-Project"),
) -> list[ApprovalRequest]:
    return get_state().list_approvals(workspace_id=x_wenda_workspace, project_id=x_wenda_project)


@router.get("/{approval_id}", response_model=ApprovalRequest)
async def get_approval(approval_id: str) -> ApprovalRequest:
    approval = get_state().get_approval(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="approval not found")
    return approval


@router.post("/{approval_id}/approve", response_model=ApprovalRequest)
async def approve_request(
    approval_id: str,
    decision: ApprovalDecision = ApprovalDecision(),
) -> ApprovalRequest:
    return _decide_approval(approval_id, decision, "approved")


@router.post("/{approval_id}/reject", response_model=ApprovalRequest)
async def reject_request(
    approval_id: str,
    decision: ApprovalDecision = ApprovalDecision(),
) -> ApprovalRequest:
    return _decide_approval(approval_id, decision, "rejected")


def _decide_approval(approval_id: str, decision: ApprovalDecision, status: str) -> ApprovalRequest:
    state = get_state()
    approval = state.get_approval(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="approval not found")
    if approval.status != "pending":
        raise HTTPException(status_code=400, detail="approval is already decided")
    approval.status = status  # type: ignore[assignment]
    approval.decision_by = decision.decided_by
    approval.decision_reason = decision.reason
    approval.updated_at = utc_now()
    state.add_approval(approval)
    if approval.run_id and approval.goal_id:
        state.add_record(
            RecordCreateRequest(
                run_id=approval.run_id,
                goal_id=approval.goal_id,
                record_type="approval",
                phase="external",
                created_by="user",
                visibility="internal",
                content=approval.model_dump(mode="json"),
                workspace_id=approval.workspace_id,
                project_id=approval.project_id,
                created_by_user_id=decision.decided_by or DEFAULT_USER_ID,
            )
        )
    approval_entity = state.world_store.get_entity_by_external("approval", approval.approval_id)
    user_entity = state.world_store.get_entity_by_external("user", decision.decided_by or DEFAULT_USER_ID)
    if approval_entity is not None and user_entity is not None:
        relation_type = "approved_by" if status == "approved" else "rejected_by"
        state.world_store.add_relation(relation_type, approval_entity.entity_id, user_entity.entity_id)
    execution_id = str(approval.metadata.get("skill_execution_id", ""))
    execution = state.get_skill_execution(execution_id) if execution_id else None
    if execution is not None:
        execution.status = "completed" if status == "approved" else "failed"
        execution.result_summary = (
            "Restricted skill execution approved by human."
            if status == "approved"
            else "Restricted skill execution rejected by human."
        )
        execution.updated_at = utc_now()
        state.add_skill_execution(execution)
        if execution.run_id:
            run = state.get_run(execution.run_id)
            if run is not None:
                run.status = "completed" if status == "approved" else "failed"
                run.final_answer = execution.result_summary
                run.updated_at = utc_now()
                state.add_run(run)
    return approval
