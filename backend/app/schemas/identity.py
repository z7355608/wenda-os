from datetime import datetime
from typing import Dict, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.time import utc_now

DEFAULT_USER_ID = "user_local_default"
DEFAULT_WORKSPACE_ID = "workspace_local_default"
DEFAULT_PROJECT_ID = "project_default"


class User(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = DEFAULT_USER_ID
    display_name: str = "Local User"
    role: Literal["owner", "member", "viewer"] = "owner"
    metadata: Dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class Workspace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: str = DEFAULT_WORKSPACE_ID
    name: str = "Local Workspace"
    owner_user_id: str = DEFAULT_USER_ID
    metadata: Dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = DEFAULT_PROJECT_ID
    workspace_id: str = DEFAULT_WORKSPACE_ID
    name: str = "Default Project"
    metadata: Dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class AccessPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: str = "policy_local_owner"
    user_id: str = DEFAULT_USER_ID
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    role: Literal["owner", "member", "viewer"] = "owner"
    created_at: datetime = Field(default_factory=utc_now)
