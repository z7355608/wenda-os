from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

RecordType = Literal[
    "goal",
    "evidence",
    "decision",
    "failure",
    "tool_invocation",
    "model_invocation",
    "retrieval",
    "verification",
    "context",
    "skill_generation",
    "skill_eval",
    "skill_version",
    "skill_import",
    "skill_export",
    "skill_rollback",
    "approval",
    "checkpoint",
    "run_replay",
    "run_fork",
    "run_compare",
    "skill_execution",
    "trust_audit",
]
RecordPhase = Literal["observe", "plan", "act", "verify", "record", "decide", "external"]
RecordVisibility = Literal["public", "internal"]
RecordCreator = Literal["system", "agent", "model", "tool", "user"]


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: Optional[str] = None
    chunk_id: Optional[str] = None
    uri: Optional[str] = None
    title: Optional[str] = None


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(default_factory=lambda: new_id("record"))
    run_id: str
    goal_id: str
    record_type: RecordType
    parent_record_id: Optional[str] = None
    phase: RecordPhase = "external"
    depends_on: List[str] = Field(default_factory=list)
    created_by: RecordCreator = "system"
    content: Dict[str, Any] = Field(default_factory=dict)
    source_refs: List[SourceRef] = Field(default_factory=list)
    supports: List[str] = Field(default_factory=list)
    contradicts: List[str] = Field(default_factory=list)
    world_entity_refs: List[str] = Field(default_factory=list)
    visibility: RecordVisibility = "internal"
    immutable: Literal[True] = True
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class RecordCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    goal_id: str
    record_type: RecordType
    parent_record_id: Optional[str] = None
    phase: RecordPhase = "external"
    depends_on: List[str] = Field(default_factory=list)
    created_by: RecordCreator = "system"
    content: Dict[str, Any] = Field(default_factory=dict)
    source_refs: List[SourceRef] = Field(default_factory=list)
    supports: List[str] = Field(default_factory=list)
    contradicts: List[str] = Field(default_factory=list)
    world_entity_refs: List[str] = Field(default_factory=list)
    visibility: RecordVisibility = "internal"
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID


class RecordGraphEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str = Field(default_factory=lambda: new_id("record_edge"))
    relation_type: Literal["depends_on", "parent_of", "supports", "contradicts"]
    source_record_id: str
    target_id: str
    target_type: Literal["record", "claim", "evidence"]
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RecordGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_id: str = Field(default_factory=lambda: new_id("record_graph"))
    run_id: str
    goal_id: Optional[str] = None
    records: List[Record] = Field(default_factory=list)
    edges: List[RecordGraphEdge] = Field(default_factory=list)
    root_record_ids: List[str] = Field(default_factory=list)
    terminal_record_ids: List[str] = Field(default_factory=list)
