from fastapi import APIRouter, Header

from backend.app.api.dependencies import get_state, get_trust_service
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_WORKSPACE_ID
from backend.app.schemas.trust import TrustAuditRecord, TrustCheckRequest, TrustCheckResult, TrustPolicy
from backend.app.trust.service import default_trust_policies

router = APIRouter(prefix="/api/trust", tags=["trust"])


@router.get("/policies", response_model=list[TrustPolicy])
async def list_trust_policies() -> list[TrustPolicy]:
    return default_trust_policies()


@router.post("/check", response_model=TrustCheckResult)
async def check_trust(request: TrustCheckRequest) -> TrustCheckResult:
    return get_trust_service(get_state()).check(request)


@router.get("/audit-records", response_model=list[TrustAuditRecord])
async def list_trust_audit_records(
    x_wenda_workspace: str = Header(DEFAULT_WORKSPACE_ID, alias="X-Wenda-Workspace"),
    x_wenda_project: str = Header(DEFAULT_PROJECT_ID, alias="X-Wenda-Project"),
) -> list[TrustAuditRecord]:
    return get_state().list_trust_audits(workspace_id=x_wenda_workspace, project_id=x_wenda_project)
