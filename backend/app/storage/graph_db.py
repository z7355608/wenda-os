import json
import logging
import sqlite3
from pathlib import Path
from threading import RLock
from typing import Any, Dict, Iterable, Iterator, List, Optional, Type, TypeVar

from pydantic import BaseModel

from backend.app.schemas.world import Claim, Evidence, WorldEntity, WorldRelation, WorldStateSnapshot

GraphObject = TypeVar("GraphObject", bound=BaseModel)


class SQLiteGraphDatabase:
    """Small persistent graph database for Phase 2.

    The graph model stays simple: entities are nodes, relations are edges, and
    claims/evidence/snapshots are persisted as graph payload tables.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_nodes (
                    entity_id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    state TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(entity_type, external_id)
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_edges (
                    relation_id TEXT PRIMARY KEY,
                    relation_type TEXT NOT NULL,
                    source_entity_id TEXT NOT NULL,
                    target_entity_id TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(relation_type, source_entity_id, target_entity_id)
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_claims (
                    claim_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    goal_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_evidence (
                    evidence_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    run_id TEXT,
                    goal_id TEXT,
                    claim_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    run_id TEXT,
                    goal_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )

    def recover(self, model: Type[GraphObject], keys: Iterable[str]) -> Iterator[GraphObject]:
        """Read only rows selected by the state DB's runs or their saved snapshot members."""
        table, key, pk = {
            WorldEntity: ("graph_nodes", "entity_id", "entity_id"),
            WorldRelation: ("graph_edges", "relation_id", "relation_id"),
            Claim: ("graph_claims", "run_id", "claim_id"),
            Evidence: ("graph_evidence", "run_id", "evidence_id"),
            WorldStateSnapshot: ("graph_snapshots", "run_id", "snapshot_id"),
        }[model]
        ids = list(keys)
        for offset in range(0, len(ids), 400):
            batch = ids[offset:offset + 400]
            params = ",".join("?" for _ in batch)
            with self._lock:
                rows = self._conn.execute(f"SELECT * FROM {table} WHERE {key} IN ({params})", batch).fetchall()
            for row in rows:
                try:
                    if "payload_json" in row.keys():
                        obj = model.model_validate_json(row["payload_json"])
                    else:
                        fields = dict(row)
                        fields["metadata"] = json.loads(fields.pop("metadata_json"))
                        obj = model.model_validate(fields)
                    if getattr(obj, pk) != row[pk] or getattr(obj, key) != row[key]:
                        raise ValueError("graph row and payload disagree")
                except (ValueError, TypeError):
                    logging.getLogger(__name__).warning("Ignored invalid %s row %s", table, row[pk])
                    continue
                yield obj

    def upsert_entity(self, entity: WorldEntity) -> str:
        payload = entity.model_dump(mode="json")
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO graph_nodes (
                    entity_id, entity_type, external_id, name, state,
                    metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_type, external_id) DO UPDATE SET
                    name=excluded.name,
                    state=excluded.state,
                    metadata_json=excluded.metadata_json,
                    updated_at=excluded.updated_at
                """,
                (
                    entity.entity_id,
                    entity.entity_type,
                    entity.external_id,
                    entity.name,
                    entity.state,
                    json.dumps(payload["metadata"], ensure_ascii=False),
                    payload["created_at"],
                    payload["updated_at"],
                ),
            )

            # A pre-existing external key retains its original ID. A fresh in-memory
            # ID would create dangling edges on every restart.
            return self._conn.execute(
                "SELECT entity_id FROM graph_nodes WHERE entity_type=? AND external_id=?",
                (entity.entity_type, entity.external_id),
            ).fetchone()[0]

    def upsert_relation(self, relation: WorldRelation) -> str:
        payload = relation.model_dump(mode="json")
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO graph_edges (
                    relation_id, relation_type, source_entity_id,
                    target_entity_id, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(relation_type, source_entity_id, target_entity_id) DO UPDATE SET
                    metadata_json=excluded.metadata_json
                """,
                (
                    relation.relation_id,
                    relation.relation_type,
                    relation.source_entity_id,
                    relation.target_entity_id,
                    json.dumps(payload["metadata"], ensure_ascii=False),
                    payload["created_at"],
                ),
            )

            return self._conn.execute(
                "SELECT relation_id FROM graph_edges WHERE relation_type=? AND source_entity_id=? AND target_entity_id=?",
                (relation.relation_type, relation.source_entity_id, relation.target_entity_id),
            ).fetchone()[0]

    def upsert_claim(self, claim: Claim) -> None:
        payload = claim.model_dump(mode="json")
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO graph_claims (claim_id, payload_json, run_id, goal_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET payload_json=excluded.payload_json
                """,
                (
                    claim.claim_id,
                    json.dumps(payload, ensure_ascii=False),
                    claim.run_id,
                    claim.goal_id,
                    payload["created_at"],
                ),
            )

    def upsert_evidence(self, evidence: Evidence) -> None:
        payload = evidence.model_dump(mode="json")
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO graph_evidence (
                    evidence_id, payload_json, run_id, goal_id, claim_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(evidence_id) DO UPDATE SET payload_json=excluded.payload_json, claim_id=excluded.claim_id
                """,
                (
                    evidence.evidence_id,
                    json.dumps(payload, ensure_ascii=False),
                    evidence.run_id,
                    evidence.goal_id,
                    evidence.claim_id,
                    payload["created_at"],
                ),
            )

    def upsert_snapshot(self, snapshot: WorldStateSnapshot) -> None:
        payload = snapshot.model_dump(mode="json")
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO graph_snapshots (snapshot_id, payload_json, run_id, goal_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(snapshot_id) DO UPDATE SET payload_json=excluded.payload_json
                """,
                (
                    snapshot.snapshot_id,
                    json.dumps(payload, ensure_ascii=False),
                    snapshot.run_id,
                    snapshot.goal_id,
                    payload["created_at"],
                ),
            )

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            tables = ["graph_nodes", "graph_edges", "graph_claims", "graph_evidence", "graph_snapshots"]
            counts = {
                table: self._conn.execute("SELECT COUNT(*) AS count FROM %s" % table).fetchone()["count"]
                for table in tables
            }
        return {
            "backend": "sqlite",
            "path": self.path,
            "persistent": self.path != ":memory:",
            "counts": counts,
        }

    def list_nodes(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM graph_nodes ORDER BY created_at LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def dump_tables(self) -> Dict[str, List[Dict[str, Any]]]:
        tables = ["graph_nodes", "graph_edges", "graph_claims", "graph_evidence", "graph_snapshots"]
        with self._lock:
            result = {
                table: [dict(row) for row in self._conn.execute("SELECT * FROM %s" % table).fetchall()]
                for table in tables
            }
        return result

    def import_tables(self, tables: Dict[str, List[Dict[str, Any]]]) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        with self._lock, self._conn:
            # Even a freshly started restore target has seeded nodes. Its existing
            # external keys retain local IDs under the ON CONFLICT clause below.
            remap = {}
            for row in tables.get("graph_nodes", []):
                self._conn.execute(
                    """
                    INSERT INTO graph_nodes(entity_id, entity_type, external_id, name, state, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(entity_type, external_id) DO UPDATE SET
                        name=excluded.name,
                        state=excluded.state,
                        metadata_json=excluded.metadata_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        row["entity_id"],
                        row["entity_type"],
                        row["external_id"],
                        row["name"],
                        row["state"],
                        row["metadata_json"],
                        row["created_at"],
                        row["updated_at"],
                    ),
                )
                remap[row["entity_id"]] = self._conn.execute(
                    "SELECT entity_id FROM graph_nodes WHERE entity_type=? AND external_id=?",
                    (row["entity_type"], row["external_id"]),
                ).fetchone()[0]
            counts["graph_nodes"] = len(tables.get("graph_nodes", []))
            counts["graph_edges"] = 0
            for row in tables.get("graph_edges", []):
                source = remap.get(row["source_entity_id"])
                target = remap.get(row["target_entity_id"])
                if not source or not target:
                    logging.getLogger(__name__).warning("Skipped orphaned edge %s", row["relation_id"])
                    continue
                self._conn.execute(
                    """
                    INSERT INTO graph_edges(relation_id, relation_type, source_entity_id, target_entity_id, metadata_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(relation_type, source_entity_id, target_entity_id) DO UPDATE SET
                        metadata_json=excluded.metadata_json
                    """,
                    (
                        row["relation_id"],
                        row["relation_type"],
                        source,
                        target,
                        row["metadata_json"],
                        row["created_at"],
                    ),
                )
                counts["graph_edges"] += 1
            for table, key in (
                ("graph_claims", "claim_id"),
                ("graph_evidence", "evidence_id"),
                ("graph_snapshots", "snapshot_id"),
            ):
                for row in tables.get(table, []):
                    columns = list(row.keys())
                    placeholders = ",".join("?" for _ in columns)
                    assignments = ",".join("%s=excluded.%s" % (column, column) for column in columns if column != key)
                    self._conn.execute(
                        """
                        INSERT INTO %s(%s) VALUES (%s)
                        ON CONFLICT(%s) DO UPDATE SET %s
                        """ % (table, ",".join(columns), placeholders, key, assignments),
                        tuple(row[column] for column in columns),
                    )
                counts[table] = len(tables.get(table, []))
        return counts

    def close(self) -> None:
        with self._lock:
            self._conn.close()
