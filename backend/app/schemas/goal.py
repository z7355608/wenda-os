from datetime import datetime
from typing import Any, Dict, List, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

GoalType = Literal[
    "project_analysis",
    "knowledge_analysis",
    "research",
    "migration_planning",
    "general",
]


class GoalDeliverable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    format: str = "markdown"


class GoalConstraints(BaseModel):
    model_config = ConfigDict(extra="allow")

    scope: str = "only_current_project"
    local_first: bool = True
    requires_evidence: bool = True
    avoid_generic_agent_platform: bool = True


class GoalSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_id: str = Field(default_factory=lambda: new_id("goal"))
    user_intent: str
    goal_type: GoalType = "general"
    success_criteria: List[str] = Field(default_factory=list)
    constraints: GoalConstraints = Field(default_factory=GoalConstraints)
    deliverables: List[GoalDeliverable] = Field(default_factory=list)
    raw_goal: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class GoalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str
    knowledge_base_ids: List[str] = Field(default_factory=lambda: ["kb_default"])
    max_iterations: int = 5
