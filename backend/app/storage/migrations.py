import hashlib
import sqlite3
from typing import Callable, List

from backend.app.core.time import utc_now
from backend.app.schemas.operations import MigrationRecord
from backend.app.storage.persistent_store import SQLiteStateStore


MigrationFn = Callable[[sqlite3.Connection], None]


class SQLiteMigrationManager:
    def __init__(self, state_store: SQLiteStateStore, graph_db_path: str) -> None:
        self.state_store = state_store
        self.graph_db_path = graph_db_path

    def apply_all(self) -> List[MigrationRecord]:
        migrations = [
            ("001", "state_store_indexes", self._state_store_indexes),
            ("002", "graph_store_indexes", self._graph_store_indexes),
            ("003", "protocol_state_indexes", self._protocol_state_indexes),
        ]
        applied = {row["version"]: row for row in self.state_store.list_migration_rows()}
        result: List[MigrationRecord] = []
        for version, name, fn in migrations:
            checksum = self._checksum(version, name)
            existing = applied.get(version)
            if existing and existing.get("checksum") == checksum:
                result.append(MigrationRecord(**existing))
                continue
            if name.startswith("graph_"):
                self._apply_graph(fn)
            else:
                self._apply_state(fn)
            record = MigrationRecord(version=version, name=name, checksum=checksum, applied_at=utc_now())
            self.state_store.add_migration_row(
                record.version,
                record.name,
                record.checksum,
                record.applied_at.isoformat(),
            )
            result.append(record)
        return result

    def _apply_state(self, fn: MigrationFn) -> None:
        with self.state_store._connect() as conn:  # noqa: SLF001 - migration owns store internals.
            fn(conn)

    def _apply_graph(self, fn: MigrationFn) -> None:
        with sqlite3.connect(self.graph_db_path) as conn:
            fn(conn)

    def _state_store_indexes(self, conn: sqlite3.Connection) -> None:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_state_object_id ON state_objects(object_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_state_updated_at ON state_objects(updated_at)")

    def _graph_store_indexes(self, conn: sqlite3.Connection) -> None:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_graph_nodes_external ON graph_nodes(entity_type, external_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_graph_edges_source ON graph_edges(source_entity_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_graph_edges_target ON graph_edges(target_entity_id)")

    def _protocol_state_indexes(self, conn: sqlite3.Connection) -> None:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_state_protocol_kind ON state_objects(kind, status, updated_at)")

    def _checksum(self, version: str, name: str) -> str:
        return hashlib.sha256(("%s:%s" % (version, name)).encode("utf-8")).hexdigest()
