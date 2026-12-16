from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now


class ProtocolCompatibilitySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["implemented", "degraded", "failed"] = "implemented"
    mcp: Dict[str, Any] = Field(default_factory=dict)
    a2a: Dict[str, Any] = Field(default_factory=dict)
    adapters: Dict[str, Any] = Field(default_factory=dict)
    boundaries: Dict[str, Any] = Field(default_factory=dict)


class MCPConformanceReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_id: str
    passed: bool
    status: str
    checks: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)


class A2ATaskAuditReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    found: bool = True
    task: Dict[str, Any] = Field(default_factory=dict)
    events: List[Dict[str, Any]] = Field(default_factory=list)
    records: List[Dict[str, Any]] = Field(default_factory=list)
    world_entities: List[Dict[str, Any]] = Field(default_factory=list)
    world_relations: List[Dict[str, Any]] = Field(default_factory=list)
    verification: Dict[str, Any] = Field(default_factory=dict)


class MigrationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    name: str
    checksum: str
    applied_at: datetime = Field(default_factory=utc_now)


class StateExportManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_id: str = Field(default_factory=lambda: new_id("state_export"))
    app: str = "Wenda OS"
    version: str
    created_at: datetime = Field(default_factory=utc_now)
    state_object_count: int = 0
    graph_counts: Dict[str, int] = Field(default_factory=dict)
    includes_payloads: bool = True


class StateExportPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest: StateExportManifest
    state_objects: List[Dict[str, Any]] = Field(default_factory=list)
    graph: Dict[str, List[Dict[str, Any]]] = Field(default_factory=dict)


class StateImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: StateExportPayload
    dry_run: bool = True
    replace_existing: bool = False


class StateImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    import_id: str = Field(default_factory=lambda: new_id("state_import"))
    dry_run: bool = True
    accepted: bool = True
    imported_state_objects: int = 0
    imported_graph_rows: Dict[str, int] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)


class BackupManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backup_id: str = Field(default_factory=lambda: new_id("backup"))
    created_at: datetime = Field(default_factory=utc_now)
    state_db_path: str
    graph_db_path: str
    backup_dir: str
    export_path: str
    state_db_copy_path: Optional[str] = None
    graph_db_copy_path: Optional[str] = None
    state_object_count: int = 0
    graph_counts: Dict[str, int] = Field(default_factory=dict)


class BackupRestoreResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backup_id: str
    restored: bool
    imported_state_objects: int = 0
    imported_graph_rows: Dict[str, int] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)


class ReadinessReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "not_ready"]
    checks: Dict[str, Any] = Field(default_factory=dict)
    errors: List[str] = Field(default_factory=list)


class MetricsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_at: datetime = Field(default_factory=utc_now)
    counts: Dict[str, int] = Field(default_factory=dict)
    storage: Dict[str, Any] = Field(default_factory=dict)
    protocols: Dict[str, Any] = Field(default_factory=dict)
