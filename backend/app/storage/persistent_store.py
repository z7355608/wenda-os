import json
import os
import sqlite3
from threading import RLock
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class SQLiteStateStore:
    """Small JSON-payload SQLite store for durable Phase 5 state."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = RLock()
        # Keep the existing state-store interface in isolated, process-local demos.
        self._memory = None
        if path == ":memory:":
            self._memory = sqlite3.connect(path, check_same_thread=False)
            self._memory.row_factory = sqlite3.Row
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        if self._memory is not None:
            return self._memory
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS state_objects (
                    kind TEXT NOT NULL,
                    object_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace_local_default',
                    project_id TEXT NOT NULL DEFAULT 'project_default',
                    status TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL,
                    PRIMARY KEY(kind, object_id)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_state_scope ON state_objects(kind, workspace_id, project_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_state_status ON state_objects(kind, status)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )

    def save_model(
        self,
        kind: str,
        object_id: str,
        model: BaseModel,
        status: str = "",
        workspace_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> None:
        payload = model.model_dump(mode="json")
        self.save_payload(kind, object_id, payload, status=status, workspace_id=workspace_id, project_id=project_id)

    def save_payload(
        self,
        kind: str,
        object_id: str,
        payload: Dict[str, Any],
        status: str = "",
        workspace_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> None:
        workspace = workspace_id or str(payload.get("workspace_id", "workspace_local_default"))
        project = project_id or str(payload.get("project_id", "project_default"))
        created_at = str(payload.get("created_at", ""))
        updated_at = str(payload.get("updated_at", created_at))
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO state_objects(kind, object_id, workspace_id, project_id, status, created_at, updated_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(kind, object_id) DO UPDATE SET
                    workspace_id=excluded.workspace_id,
                    project_id=excluded.project_id,
                    status=excluded.status,
                    updated_at=excluded.updated_at,
                    payload=excluded.payload
                """,
                (kind, object_id, workspace, project, status, created_at, updated_at, encoded),
            )

    def list_payloads(
        self,
        kind: str,
        workspace_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        query = "SELECT payload FROM state_objects WHERE kind = ?"
        params: List[Any] = [kind]
        if workspace_id is not None:
            query += " AND workspace_id = ?"
            params.append(workspace_id)
        if project_id is not None:
            query += " AND project_id = ?"
            params.append(project_id)
        query += " ORDER BY created_at, object_id"
        with self._lock, self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def get_payload(self, kind: str, object_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM state_objects WHERE kind = ? AND object_id = ?",
                (kind, object_id),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def append_local_payload(self, kind: str, object_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """First committed result wins, including on a retried Temporal activity."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO state_objects(kind, object_id, payload, project_id, workspace_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(kind, object_id) DO NOTHING",
                (kind, object_id, json.dumps(payload, ensure_ascii=False),
                 payload.get("project_id", "project_default"), payload.get("workspace_id", "workspace_local_default"),
                 payload.get("created_at", ""), payload.get("updated_at", payload.get("created_at", ""))),
            )
            row = conn.execute("SELECT payload FROM state_objects WHERE kind=? AND object_id=?",
                               (kind, object_id)).fetchone()
        return json.loads(row["payload"])

    def delete_payload(self, kind: str, object_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM state_objects WHERE kind = ? AND object_id = ?",
                (kind, object_id),
            )

    def delete_document_chunks(self, document_id: str) -> None:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT object_id, payload FROM state_objects WHERE kind = ?",
                ("document_chunk",),
            ).fetchall()
            object_ids = [
                row["object_id"]
                for row in rows
                if json.loads(row["payload"]).get("document_id") == document_id
            ]
            for object_id in object_ids:
                conn.execute(
                    "DELETE FROM state_objects WHERE kind = ? AND object_id = ?",
                    ("document_chunk", object_id),
                )

    def list_state_rows(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT kind, object_id, workspace_id, project_id, status,
                       created_at, updated_at, payload
                FROM state_objects
                ORDER BY kind, object_id
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def upsert_state_row(self, row: Dict[str, Any], replace_existing: bool = False) -> None:
        payload = row.get("payload", "{}")
        if not isinstance(payload, str):
            payload = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._lock, self._connect() as conn:
            if replace_existing:
                conn.execute(
                    "DELETE FROM state_objects WHERE kind = ? AND object_id = ?",
                    (row["kind"], row["object_id"]),
                )
            conn.execute(
                """
                INSERT INTO state_objects(kind, object_id, workspace_id, project_id, status, created_at, updated_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(kind, object_id) DO UPDATE SET
                    workspace_id=excluded.workspace_id,
                    project_id=excluded.project_id,
                    status=excluded.status,
                    updated_at=excluded.updated_at,
                    payload=excluded.payload
                """,
                (
                    row["kind"],
                    row["object_id"],
                    row.get("workspace_id", "workspace_local_default"),
                    row.get("project_id", "project_default"),
                    row.get("status", ""),
                    row.get("created_at", ""),
                    row.get("updated_at", row.get("created_at", "")),
                    payload,
                ),
            )

    def list_migration_rows(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT version, name, checksum, applied_at FROM schema_migrations ORDER BY version"
            ).fetchall()
        return [dict(row) for row in rows]

    def add_migration_row(self, version: str, name: str, checksum: str, applied_at: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schema_migrations(version, name, checksum, applied_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(version) DO UPDATE SET
                    name=excluded.name,
                    checksum=excluded.checksum,
                    applied_at=excluded.applied_at
                """,
                (version, name, checksum, applied_at),
            )

    def stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS count FROM state_objects").fetchone()["count"]
            by_kind = {
                row["kind"]: row["count"]
                for row in conn.execute(
                    "SELECT kind, COUNT(*) AS count FROM state_objects GROUP BY kind ORDER BY kind"
                ).fetchall()
            }
            migrations = conn.execute("SELECT COUNT(*) AS count FROM schema_migrations").fetchone()["count"]
        return {
            "backend": "sqlite",
            "path": self.path,
            "state_object_count": total,
            "counts_by_kind": by_kind,
            "migration_count": migrations,
        }
