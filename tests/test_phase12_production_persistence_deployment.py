from tempfile import TemporaryDirectory

from backend.app.core import config
from backend.app.schemas.compatibility import A2ATask, MCPServerRegistration, MCPToolDescriptor
from backend.app.schemas.operations import StateImportRequest
from backend.app.storage.db import AppState
from backend.app.storage.operations import ProductionOperationsService
from tests.os_flow_helpers import create_os_demo_run


def test_protocol_summary_mcp_conformance_and_a2a_audit(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    server = client.post(
        "/api/compatibility/mcp/servers",
        json={
            "name": "Conformance MCP",
            "transport": "local",
            "tools": [
                {"name": "remote_lookup", "description": "Remote lookup"},
                {"name": "remote_delete", "description": "Dangerous remote delete", "permission_level": "dangerous"},
            ],
        },
    ).json()
    client.post("/api/compatibility/mcp/servers/%s/connect" % server["server_id"])
    task = client.post(
        "/api/compatibility/a2a/tasks",
        json={"task_id": "task_audit_phase12", "external_agent": "audit_agent", "goal": "audit", "status": "submitted"},
    ).json()
    callback = client.post(
        "/api/compatibility/a2a/tasks/callback",
        json={
            "task_id": task["task_id"],
            "external_agent": "audit_agent",
            "status": "failed",
            "run_id": flow["run"]["run_id"],
            "message": "failed for audit",
        },
    ).json()

    summary = client.get("/api/compatibility/protocols/summary").json()
    conformance = client.get("/api/compatibility/mcp/servers/%s/conformance" % server["server_id"]).json()
    audit = client.get("/api/compatibility/a2a/tasks/%s/audit" % task["task_id"]).json()

    assert summary["mcp"]["remote_execution_enabled"] is False
    assert summary["a2a"]["federation_enabled"] is False
    assert conformance["checks"]["public_discovery_safe_only"] is True
    assert conformance["checks"]["dangerous_blocked"] is True
    assert conformance["passed"] is True
    assert audit["task_id"] == task["task_id"]
    assert audit["events"]
    assert audit["verification"]["failed_callback_recorded"] is True
    assert callback["verification"]["verified"] is False


def test_migration_manager_is_idempotent_and_state_exports_imports(monkeypatch) -> None:
    with TemporaryDirectory() as tmp_dir:
        state_path = "%s/state.sqlite3" % tmp_dir
        graph_path = "%s/graph.sqlite3" % tmp_dir
        monkeypatch.setattr(config.settings, "graph_db_path", graph_path)
        state = AppState(state_db_path=state_path)
        first_versions = [item.version for item in state.applied_migrations]
        restarted = AppState(state_db_path=state_path)
        second_versions = [item.version for item in restarted.applied_migrations]

        service = ProductionOperationsService(restarted)
        exported = service.export_state()
        dry_run = service.import_state(StateImportRequest(payload=exported, dry_run=True, replace_existing=False))

        assert first_versions == ["001", "002", "003"]
        assert second_versions == first_versions
        assert exported.manifest.state_object_count >= 4
        assert dry_run.accepted is True
        assert dry_run.dry_run is True
        assert dry_run.imported_state_objects == exported.manifest.state_object_count


def test_backup_restore_recovers_protocol_registries(monkeypatch) -> None:
    with TemporaryDirectory() as tmp_dir:
        backup_dir = "%s/backups" % tmp_dir
        source_state_path = "%s/source.sqlite3" % tmp_dir
        restored_state_path = "%s/restored.sqlite3" % tmp_dir
        graph_path = "%s/graph.sqlite3" % tmp_dir
        monkeypatch.setattr(config.settings, "backup_dir", backup_dir)
        monkeypatch.setattr(config.settings, "graph_db_path", graph_path)
        monkeypatch.setattr(config.settings, "state_db_path", source_state_path)

        source = AppState(state_db_path=source_state_path)
        source.add_mcp_server(
            MCPServerRegistration(
                name="Backup MCP",
                transport="local",
                tools=[MCPToolDescriptor(name="backup_lookup")],
            )
        )
        source.add_a2a_task(A2ATask(task_id="task_backup_restore", external_agent="backup_agent", goal="restore"))
        backup = ProductionOperationsService(source).create_backup()

        monkeypatch.setattr(config.settings, "state_db_path", restored_state_path)
        restored = AppState(state_db_path=restored_state_path)
        restore_result = ProductionOperationsService(restored).restore_backup(backup.backup_id)
        hydrated = AppState(state_db_path=restored_state_path)

        assert restore_result.restored is True
        assert hydrated.list_mcp_servers()[0].name == "Backup MCP"
        assert hydrated.get_a2a_task("task_backup_restore") is not None


def test_readiness_metrics_and_admin_api(live_flow) -> None:
    flow = live_flow
    client = flow["client"]

    live = client.get("/api/health/live")
    ready = client.get("/api/health/ready")
    metrics = client.get("/api/metrics")
    exported = client.post("/api/admin/state/export")
    dry_run = client.post("/api/admin/state/import", json={"payload": exported.json(), "dry_run": True})

    assert live.status_code == 200
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert metrics.status_code == 200
    assert metrics.json()["counts"]["runs"] >= 1
    assert exported.status_code == 200
    assert exported.json()["manifest"]["state_object_count"] >= 1
    assert dry_run.status_code == 200
    assert dry_run.json()["dry_run"] is True
