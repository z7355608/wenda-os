import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

from backend.app.core.config import settings
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID
from backend.app.schemas.operations import (
    BackupManifest,
    BackupRestoreResult,
    MetricsSnapshot,
    ReadinessReport,
    StateExportManifest,
    StateExportPayload,
    StateImportRequest,
    StateImportResult,
)


class ProductionOperationsService:
    def __init__(self, state: Any) -> None:
        self.state = state

    def export_state(self) -> StateExportPayload:
        state_rows = self.state.persistent_store.list_state_rows()
        graph = self.state.graph_db.dump_tables()
        manifest = StateExportManifest(
            version=settings.version,
            state_object_count=len(state_rows),
            graph_counts={table: len(rows) for table, rows in graph.items()},
        )
        return StateExportPayload(manifest=manifest, state_objects=state_rows, graph=graph)

    def import_state(self, request: StateImportRequest) -> StateImportResult:
        errors: List[str] = []
        warnings: List[str] = []
        payload = request.payload
        if payload.manifest.app != "Wenda OS":
            errors.append("unsupported export app: %s" % payload.manifest.app)
        if errors:
            return StateImportResult(dry_run=request.dry_run, accepted=False, errors=errors)
        if request.dry_run:
            return StateImportResult(
                dry_run=True,
                accepted=True,
                imported_state_objects=len(payload.state_objects),
                imported_graph_rows={table: len(rows) for table, rows in payload.graph.items()},
                warnings=warnings,
            )
        for row in payload.state_objects:
            self.state.persistent_store.upsert_state_row(row, replace_existing=request.replace_existing)
        graph_counts = self.state.graph_db.import_tables(payload.graph)
        return StateImportResult(
            dry_run=False,
            accepted=True,
            imported_state_objects=len(payload.state_objects),
            imported_graph_rows=graph_counts,
            warnings=warnings,
        )

    def create_backup(self) -> BackupManifest:
        export = self.export_state()
        backup_root = Path(settings.backup_dir)
        backup_dir = backup_root / export.manifest.export_id
        backup_dir.mkdir(parents=True, exist_ok=True)
        export_path = backup_dir / "state_export.json"
        export_path.write_text(export.model_dump_json(indent=2), encoding="utf-8")

        state_copy = None
        if Path(settings.state_db_path).exists():
            state_copy = backup_dir / "wenda_os.sqlite3"
            shutil.copyfile(settings.state_db_path, state_copy)
        graph_copy = None
        if Path(settings.graph_db_path).exists():
            graph_copy = backup_dir / "wenda_graph.sqlite3"
            shutil.copyfile(settings.graph_db_path, graph_copy)

        manifest = BackupManifest(
            backup_id=export.manifest.export_id,
            state_db_path=settings.state_db_path,
            graph_db_path=settings.graph_db_path,
            backup_dir=str(backup_dir),
            export_path=str(export_path),
            state_db_copy_path=str(state_copy) if state_copy else None,
            graph_db_copy_path=str(graph_copy) if graph_copy else None,
            state_object_count=export.manifest.state_object_count,
            graph_counts=export.manifest.graph_counts,
        )
        (backup_dir / "backup_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        return manifest

    def list_backups(self) -> List[BackupManifest]:
        root = Path(settings.backup_dir)
        if not root.exists():
            return []
        manifests: List[BackupManifest] = []
        for path in sorted(root.glob("*/backup_manifest.json")):
            try:
                manifests.append(BackupManifest.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return manifests

    def restore_backup(self, backup_id: str) -> BackupRestoreResult:
        manifest_path = Path(settings.backup_dir) / backup_id / "backup_manifest.json"
        if not manifest_path.exists():
            return BackupRestoreResult(backup_id=backup_id, restored=False, errors=["backup not found"])
        manifest = BackupManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        export_path = Path(manifest.export_path)
        if not export_path.exists():
            return BackupRestoreResult(backup_id=backup_id, restored=False, errors=["backup export payload not found"])
        payload = StateExportPayload.model_validate_json(export_path.read_text(encoding="utf-8"))
        result = self.import_state(StateImportRequest(payload=payload, dry_run=False, replace_existing=True))
        return BackupRestoreResult(
            backup_id=backup_id,
            restored=result.accepted and not result.errors,
            imported_state_objects=result.imported_state_objects,
            imported_graph_rows=result.imported_graph_rows,
            warnings=result.warnings,
            errors=result.errors,
        )

    def readiness(self) -> ReadinessReport:
        checks: Dict[str, Any] = {}
        errors: List[str] = []
        state_stats = self.state.persistent_store.stats()
        graph_stats = self.state.graph_db.stats()
        checks["state_db"] = {"path": state_stats["path"], "ok": True, "state_object_count": state_stats["state_object_count"]}
        checks["graph_db"] = {"path": graph_stats["path"], "ok": True, "counts": graph_stats["counts"]}
        console_path = Path(__file__).resolve().parents[1] / "static" / "console" / "index.html"
        checks["console"] = {"path": str(console_path), "ok": console_path.exists()}
        if not console_path.exists():
            errors.append("console static index is missing")
        checks["default_identity"] = {
            "user": DEFAULT_USER_ID in self.state.users,
            "workspace": DEFAULT_WORKSPACE_ID in self.state.workspaces,
            "project": DEFAULT_PROJECT_ID in self.state.projects,
        }
        if not all(checks["default_identity"].values()):
            errors.append("default identity scope is incomplete")
        required_tools = {"search_knowledge", "read_record", "read_document_chunk"}
        missing_tools = sorted(required_tools - set(self.state.tool_specs.keys()))
        checks["required_tools"] = {"ok": not missing_tools, "missing": missing_tools}
        if missing_tools:
            errors.append("required tools missing: %s" % ", ".join(missing_tools))
        checks["migrations"] = {
            "ok": bool(getattr(self.state, "applied_migrations", [])),
            "versions": [item.version for item in getattr(self.state, "applied_migrations", [])],
        }
        return ReadinessReport(status="ready" if not errors else "not_ready", checks=checks, errors=errors)

    def metrics(self) -> MetricsSnapshot:
        return MetricsSnapshot(
            created_at=utc_now(),
            counts={
                "goals": len(self.state.goals),
                "runs": len(self.state.runs),
                "records": len(self.state.record_store._records),  # noqa: SLF001 - metrics read-only.
                "approvals": len(self.state.approvals),
                "skills": len(self.state.skill_store.list()),
                "tool_specs": len(self.state.tool_specs),
                "tool_invocations": len(self.state.tool_invocations),
                "eval_cases": len(self.state.eval_cases_by_id),
                "mcp_servers": len(self.state.mcp_servers),
                "a2a_tasks": len(self.state.a2a_tasks),
            },
            storage={
                "state": self.state.persistent_store.stats(),
                "graph": self.state.graph_db.stats(),
            },
            protocols={
                "remote_execution_enabled": False,
                "mcp_servers": len(self.state.mcp_servers),
                "a2a_agent_cards": len(self.state.a2a_agent_cards),
                "adapter_bindings": len(self.state.adapter_bindings),
            },
        )
