from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

ApprovalStatus = Literal["pending", "approved", "rejected", "expired"]


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(default_factory=lambda: new_id("approval"))
    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    action_type: str
    action_ref: str = ""
    reason: str = ""
    requested_by: str = "system"
    status: ApprovalStatus = "pending"
    decision_by: Optional[str] = None
    decision_reason: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = ""
    decided_by: str = DEFAULT_USER_ID
