import logging
from threading import RLock
from typing import Dict, List, Optional, Set, Tuple

from backend.app.schemas.record import Record
from backend.app.schemas.world import (
    Claim,
    Evidence,
    EvidenceGraph,
    WorldEntity,
    WorldEntityType,
    WorldGraph,
    WorldRelation,
    WorldRelationType,
    WorldStateSnapshot,
)
from backend.app.storage.graph_db import SQLiteGraphDatabase


class WorldStore:
    """In-memory graph-shaped world model for the OS Kernel MVP."""

    def __init__(self, graph_db: Optional[SQLiteGraphDatabase] = None) -> None:
        self._entities: Dict[str, WorldEntity] = {}
        self._entity_keys: Dict[Tuple[str, str], str] = {}
        self._relations: Dict[str, WorldRelation] = {}
        self._relation_keys: Dict[Tuple[str, str, str], str] = {}
        self._claims: Dict[str, Claim] = {}
        self._evidence: Dict[str, Evidence] = {}
        self._snapshots: Dict[str, WorldStateSnapshot] = {}
        self._snapshots_by_run: Dict[str, WorldStateSnapshot] = {}
        self.graph_db = graph_db
        self._lock = RLock()

    def restore_runs(self, run_goals: Dict[str, str]) -> None:
        """Hydrate the state store's graph before registering boot resources.

        The graph file can outlive its paired state DB. Never import unrelated
        runs, disconnected edges, or invent new IDs for incomplete snapshots.
        """
        db = self.graph_db
        if db is None or not run_goals:
            return
        snapshots = [s for s in db.recover(WorldStateSnapshot, run_goals)
                     if not s.goal_id or s.goal_id == run_goals[s.run_id]]
        entities = {key for s in snapshots for key in s.entity_ids}
        relations = {key for s in snapshots for key in s.relation_ids}
        for node in db.recover(WorldEntity, entities):
            owner = self._owner_run_id(node)
            if owner and owner not in run_goals:
                continue
            self._entities[node.entity_id] = node
            self._entity_keys[(node.entity_type, node.external_id)] = node.entity_id
        for edge in db.recover(WorldRelation, relations):
            if edge.source_entity_id not in self._entities or edge.target_entity_id not in self._entities:
                continue
            self._relations[edge.relation_id] = edge
            self._relation_keys[(edge.relation_type, edge.source_entity_id, edge.target_entity_id)] = edge.relation_id
        for claim in db.recover(Claim, run_goals):
            if not claim.goal_id or claim.goal_id == run_goals[claim.run_id]:
                self._claims[claim.claim_id] = claim
        for evidence in db.recover(Evidence, run_goals):
            if not evidence.goal_id or evidence.goal_id == run_goals[evidence.run_id]:
                self._evidence[evidence.evidence_id] = evidence
                node = self.get_entity_by_external("evidence", evidence.evidence_id)
                if node:
                    node.metadata = evidence.model_dump(mode="json")
        for s in sorted(snapshots, key=lambda item: item.created_at):
            if (not set(s.entity_ids) <= self._entities.keys() or not set(s.relation_ids) <= self._relations.keys()
                    or not set(s.claim_ids) <= self._claims.keys() or not set(s.evidence_ids) <= self._evidence.keys()):
                logging.getLogger(__name__).warning("Incomplete world snapshot %s", s.snapshot_id)
                continue
            self._snapshots[s.snapshot_id] = s
            self._snapshots_by_run[s.run_id] = s
            node = self.get_entity_by_external("world_state_snapshot", s.snapshot_id)
            if node:
                node.metadata = s.model_dump(mode="json")

    def register_entity(
        self,
        entity_type: WorldEntityType,
        external_id: str,
        name: str,
        state: str = "active",
        metadata: Optional[dict] = None,
    ) -> WorldEntity:
        key = (entity_type, external_id)
        with self._lock:
            existing_id = self._entity_keys.get(key)
            if existing_id:
                entity = self._entities[existing_id]
                entity.state = state
                if metadata:
                    entity.metadata.update(metadata)
                if self.graph_db is not None:
                    self.graph_db.upsert_entity(entity)
                return entity
            entity = WorldEntity(
                entity_type=entity_type,
                external_id=external_id,
                name=name,
                state=state,
                metadata=metadata or {},
            )
            if self.graph_db is not None:
                entity.entity_id = self.graph_db.upsert_entity(entity)
            self._entities[entity.entity_id] = entity
            self._entity_keys[key] = entity.entity_id
            return entity

    def get_entity_by_external(
        self,
        entity_type: WorldEntityType,
        external_id: str,
    ) -> Optional[WorldEntity]:
        with self._lock:
            entity_id = self._entity_keys.get((entity_type, external_id))
            return self._entities.get(entity_id) if entity_id else None

    def list_entities(
        self,
        entity_type: Optional[WorldEntityType] = None,
        external_id: Optional[str] = None,
        run_id: Optional[str] = None,
        goal_id: Optional[str] = None,
    ) -> List[WorldEntity]:
        with self._lock:
            entities = list(self._entities.values())
            scoped_entity_ids = self._scoped_entity_ids_locked(run_id=run_id, goal_id=goal_id)
        if scoped_entity_ids is not None:
            entities = [entity for entity in entities if entity.entity_id in scoped_entity_ids]
        if entity_type is not None:
            entities = [entity for entity in entities if entity.entity_type == entity_type]
        if external_id is not None:
            entities = [entity for entity in entities if entity.external_id == external_id]
        return sorted(entities, key=lambda item: item.created_at)

    def add_relation(
        self,
        relation_type: WorldRelationType,
        source_entity_id: str,
        target_entity_id: str,
        metadata: Optional[dict] = None,
    ) -> WorldRelation:
        key = (relation_type, source_entity_id, target_entity_id)
        with self._lock:
            existing_id = self._relation_keys.get(key)
            if existing_id:
                relation = self._relations[existing_id]
                if metadata:
                    relation.metadata.update(metadata)
                    if self.graph_db is not None:
                        self.graph_db.upsert_relation(relation)
                return relation
            relation = WorldRelation(
                relation_type=relation_type,
                source_entity_id=source_entity_id,
                target_entity_id=target_entity_id,
                metadata=metadata or {},
            )
            if self.graph_db is not None:
                relation.relation_id = self.graph_db.upsert_relation(relation)
            self._relations[relation.relation_id] = relation
            self._relation_keys[key] = relation.relation_id
            return relation

    def add_relation_by_external(
        self,
        relation_type: WorldRelationType,
        source_type: WorldEntityType,
        source_external_id: str,
        target_type: WorldEntityType,
        target_external_id: str,
        metadata: Optional[dict] = None,
    ) -> Optional[WorldRelation]:
        source = self.get_entity_by_external(source_type, source_external_id)
        target = self.get_entity_by_external(target_type, target_external_id)
        if source is None or target is None:
            return None
        return self.add_relation(relation_type, source.entity_id, target.entity_id, metadata)

    def list_relations(
        self,
        relation_type: Optional[WorldRelationType] = None,
        source_entity_id: Optional[str] = None,
        target_entity_id: Optional[str] = None,
        run_id: Optional[str] = None,
        goal_id: Optional[str] = None,
    ) -> List[WorldRelation]:
        with self._lock:
            relations = list(self._relations.values())
            scoped_entity_ids = self._scoped_entity_ids_locked(run_id=run_id, goal_id=goal_id)
        if scoped_entity_ids is not None:
            relations = [
                relation for relation in relations
                if relation.source_entity_id in scoped_entity_ids
                and relation.target_entity_id in scoped_entity_ids
            ]
        if relation_type is not None:
            relations = [relation for relation in relations if relation.relation_type == relation_type]
        if source_entity_id is not None:
            relations = [relation for relation in relations if relation.source_entity_id == source_entity_id]
        if target_entity_id is not None:
            relations = [relation for relation in relations if relation.target_entity_id == target_entity_id]
        return sorted(relations, key=lambda item: item.created_at)

    def register_record(self, record: Record) -> None:
        """Use the same edge semantics for AppState, standalone loops and tools."""
        rid = record.record_id
        self.register_entity("record", rid, record.record_type, metadata=record.model_dump(mode="json"))
        self.add_relation_by_external("produces_record", "run", record.run_id, "record", rid)
        if record.parent_record_id:
            self.add_relation_by_external("parent_of", "record", record.parent_record_id, "record", rid)
        for dependency in record.depends_on:
            self.add_relation_by_external("depends_on", "record", rid, "record", dependency)
        for ref in record.source_refs:
            if ref.chunk_id:
                self.add_relation_by_external("references_source", "record", rid, "chunk", ref.chunk_id)
            if ref.document_id:
                self.add_relation_by_external("references_source", "record", rid, "document", ref.document_id)
        ids = record.content.get("evidence_ids")
        if isinstance(ids, list) and record.record_type in {"evidence", "failure", "verification"}:
            for eid in ids:
                item = self.get_evidence(eid) if isinstance(eid, str) else None
                if item and item.run_id == record.run_id:
                    self.add_relation_by_external("references_evidence", "record", rid, "evidence", eid)
        for target in record.supports:
            self.add_relation_by_external("references_evidence", "record", rid, "evidence", target)
            if record.record_type == "verification":
                self.add_relation_by_external("verifies", "record", rid, "claim", target)
        for target in record.contradicts:
            self.add_relation_by_external("contradicts", "record", rid, "evidence", target)
            self.add_relation_by_external("contradicts", "record", rid, "claim", target)

    def add_claim(self, claim: Claim) -> Claim:
        with self._lock:
            self._claims[claim.claim_id] = claim
        if self.graph_db is not None:
            self.graph_db.upsert_claim(claim)
        self.register_entity("claim", claim.claim_id, claim.text[:80], metadata=claim.model_dump(mode="json"))
        return claim

    def update_claim(self, claim: Claim) -> Claim:
        with self._lock:
            self._claims[claim.claim_id] = claim
        if self.graph_db is not None:
            self.graph_db.upsert_claim(claim)
        entity = self.get_entity_by_external("claim", claim.claim_id)
        if entity is not None:
            entity.state = claim.status
            entity.metadata = claim.model_dump(mode="json")
            if self.graph_db is not None:
                self.graph_db.upsert_entity(entity)
        return claim

    def get_claim(self, claim_id: str) -> Optional[Claim]:
        with self._lock:
            return self._claims.get(claim_id)

    def list_claims(
        self,
        run_id: Optional[str] = None,
        goal_id: Optional[str] = None,
    ) -> List[Claim]:
        with self._lock:
            claims = list(self._claims.values())
        if run_id is not None:
            claims = [claim for claim in claims if claim.run_id == run_id]
        if goal_id is not None:
            claims = [claim for claim in claims if claim.goal_id == goal_id]
        return sorted(claims, key=lambda item: item.created_at)

    def add_evidence(self, evidence: Evidence) -> Evidence:
        with self._lock:
            self._evidence[evidence.evidence_id] = evidence
        if self.graph_db is not None:
            self.graph_db.upsert_evidence(evidence)
        self.register_entity(
            "evidence",
            evidence.evidence_id,
            "Evidence %s" % evidence.evidence_id,
            metadata=evidence.model_dump(mode="json"),
        )
        return evidence

    def get_evidence(self, evidence_id: str) -> Optional[Evidence]:
        with self._lock:
            return self._evidence.get(evidence_id)

    def list_evidence(
        self,
        run_id: Optional[str] = None,
        goal_id: Optional[str] = None,
        claim_id: Optional[str] = None,
    ) -> List[Evidence]:
        with self._lock:
            evidence_items = list(self._evidence.values())
        if run_id is not None:
            evidence_items = [item for item in evidence_items if item.run_id == run_id]
        if goal_id is not None:
            evidence_items = [item for item in evidence_items if item.goal_id == goal_id]
        if claim_id is not None:
            claim = self.get_claim(claim_id)
            evidence_items = [item for item in evidence_items if item.claim_id == claim_id
                              or (claim and item.run_id == claim.run_id and item.evidence_id in claim.supported_by)]
        return sorted(evidence_items, key=lambda item: item.created_at)

    def create_snapshot(self, run_id: str, goal_id: str = None, summary: str = "") -> WorldStateSnapshot:
        with self._lock:
            entity_ids, relation_ids, claim_ids, evidence_ids, record_ids = self._snapshot_members_locked(run_id)
            snapshot = WorldStateSnapshot(
                run_id=run_id,
                goal_id=goal_id,
                entity_ids=sorted(entity_ids),
                relation_ids=relation_ids,
                claim_ids=sorted(claim_ids),
                evidence_ids=sorted(evidence_ids),
                record_ids=sorted(record_ids),
                summary=summary,
            )
            self._snapshots[snapshot.snapshot_id] = snapshot
            self._snapshots_by_run[run_id] = snapshot
            if self.graph_db is not None:
                self.graph_db.upsert_snapshot(snapshot)
            return snapshot

    def get_snapshot_for_run(self, run_id: str, snapshot_id: Optional[str] = None) -> Optional[WorldStateSnapshot]:
        with self._lock:
            if snapshot_id:
                snapshot = self._snapshots.get(snapshot_id)
                return snapshot if snapshot and snapshot.run_id == run_id else None
            return self._snapshots_by_run.get(run_id)

    def refresh_snapshot_for_run(self, run_id: str, goal_id: str = None, summary: str = "") -> Optional[WorldStateSnapshot]:
        with self._lock:
            existing = self._snapshots_by_run.get(run_id)
            if existing is None:
                return None
            entity_ids, relation_ids, claim_ids, evidence_ids, record_ids = self._snapshot_members_locked(run_id)
            refreshed = WorldStateSnapshot(
                snapshot_id=existing.snapshot_id,
                run_id=run_id,
                goal_id=goal_id or existing.goal_id,
                entity_ids=sorted(entity_ids),
                relation_ids=relation_ids,
                claim_ids=sorted(claim_ids),
                evidence_ids=sorted(evidence_ids),
                record_ids=sorted(record_ids),
                summary=summary or existing.summary,
                created_at=existing.created_at,
            )
            self._snapshots[refreshed.snapshot_id] = refreshed
            self._snapshots_by_run[run_id] = refreshed
            if self.graph_db is not None:
                self.graph_db.upsert_snapshot(refreshed)
            snapshot_entity = self.get_entity_by_external("world_state_snapshot", refreshed.snapshot_id)
            if snapshot_entity is not None:
                snapshot_entity.metadata = refreshed.model_dump(mode="json")
                if self.graph_db is not None:
                    self.graph_db.upsert_entity(snapshot_entity)
            return refreshed

    def graph_for_run(self, run_id: str) -> WorldGraph:
        run_entity = self.get_entity_by_external("run", run_id)
        goal_id = run_entity.metadata.get("goal_id") if run_entity is not None else None
        return self._graph_for_scope("run", run_id, run_id=run_id, goal_id=goal_id)

    def graph_for_goal(self, goal_id: str) -> WorldGraph:
        return self._graph_for_scope("goal", goal_id, goal_id=goal_id)

    def evidence_graph_for_run(self, run_id: str) -> EvidenceGraph:
        claims = self.list_claims(run_id=run_id)
        evidence_items = self.list_evidence(run_id=run_id)
        node_ids = self._entity_ids_for_external("claim", [claim.claim_id for claim in claims])
        node_ids.update(self._entity_ids_for_external("evidence", [item.evidence_id for item in evidence_items]))
        relations = self._relations_touching(node_ids, run_id)
        goal_id = claims[0].goal_id if claims else (evidence_items[0].goal_id if evidence_items else None)
        return EvidenceGraph(
            graph_id="evidence_graph_%s" % run_id,
            run_id=run_id,
            goal_id=goal_id,
            claims=claims,
            evidence=evidence_items,
            relations=relations,
            summary={
                "claim_count": len(claims),
                "evidence_count": len(evidence_items),
                "relation_count": len(relations),
            },
        )

    def evidence_graph_for_claim(self, claim_id: str) -> EvidenceGraph:
        claim = self.get_claim(claim_id)
        claims = [claim] if claim is not None else []
        evidence_items = self.list_evidence(claim_id=claim_id)
        node_ids = self._entity_ids_for_external("claim", [claim_id])
        node_ids.update(self._entity_ids_for_external("evidence", [item.evidence_id for item in evidence_items]))
        relations = self._relations_touching(node_ids, claim.run_id) if claim else []
        return EvidenceGraph(
            graph_id="evidence_graph_claim_%s" % claim_id,
            run_id=claim.run_id if claim is not None else None,
            goal_id=claim.goal_id if claim is not None else None,
            claims=claims,
            evidence=evidence_items,
            relations=relations,
            summary={
                "claim_count": len(claims),
                "evidence_count": len(evidence_items),
                "relation_count": len(relations),
            },
        )

    def _graph_for_scope(
        self,
        scope_type: str,
        scope_id: str,
        run_id: Optional[str] = None,
        goal_id: Optional[str] = None,
    ) -> WorldGraph:
        with self._lock:
            entity_ids = self._scoped_entity_ids_locked(run_id=run_id, goal_id=goal_id) or set()
            relations = self._relations_between(entity_ids)
            entities = sorted((self._entities[key] for key in entity_ids), key=lambda item: item.created_at)
            records = [
                entity.metadata
                for entity in entities
                if entity.entity_type == "record"
            ]
            claims = [
                self._claims[e.external_id] for e in entities
                if e.entity_type == "claim" and e.external_id in self._claims
            ]
            evidence_items = [
                self._evidence[e.external_id] for e in entities
                if e.entity_type == "evidence" and e.external_id in self._evidence
            ]
        return WorldGraph(
            graph_id="world_graph_%s_%s" % (scope_type, scope_id),
            scope_type=scope_type,  # type: ignore[arg-type]
            scope_id=scope_id,
            run_id=run_id,
            goal_id=goal_id,
            entities=entities,
            relations=relations,
            records=sorted(records, key=lambda item: item.get("created_at", "")),
            claims=claims,
            evidence=evidence_items,
            summary={
                "entity_count": len(entities),
                "relation_count": len(relations),
                "record_count": len(records),
                "claim_count": len(claims),
                "evidence_count": len(evidence_items),
            },
        )

    def _entity_ids_for_external(
        self,
        entity_type: WorldEntityType,
        external_ids: List[str],
    ) -> Set[str]:
        with self._lock:
            return {
                entity_id
                for key, entity_id in self._entity_keys.items()
                if key[0] == entity_type and key[1] in external_ids
            }

    def _relations_between(self, entity_ids: Set[str]) -> List[WorldRelation]:
        with self._lock:
            relations = [
                relation for relation in self._relations.values()
                if relation.source_entity_id in entity_ids
                and relation.target_entity_id in entity_ids
            ]
        return sorted(relations, key=lambda item: item.created_at)

    def _relations_touching(self, entity_ids: Set[str], run_id: str) -> List[WorldRelation]:
        return [
            edge for edge in self.list_relations(run_id=run_id)
            if edge.source_entity_id in entity_ids or edge.target_entity_id in entity_ids
        ]

    def _snapshot_members_locked(
        self, run_id: str,
    ) -> Tuple[Set[str], List[str], List[str], List[str], List[str]]:
        entity_ids = self._scoped_entity_ids_locked(run_id=run_id) or set()
        relation_ids = sorted(edge.relation_id for edge in self._relations_between(entity_ids))
        entities = [self._entities[key] for key in entity_ids]
        claim_ids = [e.external_id for e in entities if e.entity_type == "claim"]
        evidence_ids = [e.external_id for e in entities if e.entity_type == "evidence"]
        record_ids = [e.external_id for e in entities if e.entity_type == "record"]
        return entity_ids, relation_ids, claim_ids, evidence_ids, record_ids

    @staticmethod
    def _owner_run_id(entity: WorldEntity) -> Optional[str]:
        if entity.entity_type == "run":
            return entity.external_id
        if entity.entity_type == "eval_case" and entity.metadata.get("target_type") == "run":
            return entity.metadata.get("target_id")
        return entity.metadata.get("run_id")

    def _scoped_entity_ids_locked(
        self,
        run_id: Optional[str] = None,
        goal_id: Optional[str] = None,
    ) -> Optional[Set[str]]:
        """Use the same run boundary for graph, list filters and snapshots."""
        if run_id is None and goal_id is None:
            return None
        if run_id is not None:
            run = self.get_entity_by_external("run", run_id)
            run_goal_id = run.metadata.get("goal_id") if run else None
            if goal_id is not None and run_goal_id != goal_id:
                return set()
            goal_id = run_goal_id
            run_ids = {run_id}
        else:
            run_ids = {
                e.external_id for e in self._entities.values()
                if e.entity_type == "run" and e.metadata.get("goal_id") == goal_id
            }

        # A goal can own several runs. Only expand from the selected runs and
        # their own artifacts, never from a shared goal, tool or cited chunk.
        owned = set()
        for entity in self._entities.values():
            owner = self._owner_run_id(entity)
            if owner in run_ids or (
                run_id is None and owner is None and entity.metadata.get("goal_id") == goal_id
            ):
                owned.add(entity.entity_id)
        members = set(owned)
        if goal_id is not None:
            goal_key = self._entity_keys.get(("goal", goal_id))
            if goal_key:
                members.add(goal_key)

        parents: Dict[str, Set[str]] = {}
        for edge in self._relations.values():
            source, target = edge.source_entity_id, edge.target_entity_id
            if edge.relation_type == "contains":
                parents.setdefault(target, set()).add(source)
                continue
            if source in owned:
                peer = target
            elif target in owned:
                peer = source
            else:
                continue
            if peer in members or peer not in self._entities:
                continue
            entity = self._entities[peer]
            # Explicit lineage can name another run, but its records stay out.
            if entity.entity_type == "run":
                if edge.relation_type in {"forked_from", "compares"}:
                    members.add(peer)
            elif entity.entity_type == "skill" or self._owner_run_id(entity) is None:
                members.add(peer)

        # Follow containment upwards only. Sibling chunks and documents may
        # have been retrieved by completely different runs in this knowledge base.
        pending = list(members)
        while pending:
            for parent in parents.get(pending.pop(), ()):
                if parent not in members and parent in self._entities:
                    members.add(parent)
                    pending.append(parent)
        return members
