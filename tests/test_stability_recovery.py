"""Storage regression checks that use real on-disk SQLite files and no inference."""
from contextlib import closing
import sqlite3

from backend.app.core.config import settings
from backend.app.schemas.world import Claim, Evidence
from backend.app.storage.db import AppState
from backend.app.storage.graph_db import SQLiteGraphDatabase
from backend.app.storage.world_store import WorldStore


def test_equal_score_citation_numbers_survive_reopening_the_store(tmp_path):
    from backend.app.schemas.document import Document, DocumentChunk
    from backend.app.storage.file_store import FileStore
    from backend.app.storage.persistent_store import SQLiteStateStore
    from backend.app.storage.vector_store import VectorStore

    path = str(tmp_path / "rank.sqlite")
    store = FileStore(SQLiteStateStore(path))
    documents = [Document(knowledge_base_id="ties", title=str(n), source_path="", file_type="txt")
                 for n in range(8)]
    for doc in reversed(documents):
        store.add_document(doc, [DocumentChunk(document_id=doc.document_id, text="库存 42 件。")])
    for current in (store, FileStore(SQLiteStateStore(path))):
        hits = VectorStore(current).search("库存", ["ties"], top_k=5, retrieval_type="keyword")
        assert [h.chunk.document_id for h in hits] == [doc.document_id for doc in documents[:5]]


def test_missing_graph_tables_and_repeat_boot_keep_ids(tmp_path, monkeypatch):
    graph = tmp_path / "graph.sqlite"
    with closing(sqlite3.connect(graph)) as conn:
        conn.execute("CREATE TABLE legacy (id INTEGER PRIMARY KEY)")
    monkeypatch.setattr(settings, "graph_db_path", str(graph))
    state_path = str(tmp_path / "state.sqlite")
    first = AppState(state_path)
    try:
        keys = {(e.entity_type, e.external_id): e.entity_id for e in first.world_store.list_entities()}
        edges = [e.relation_id for e in first.world_store.list_relations()]
        previous = first.graph_db.stats()["counts"]
    finally:
        first.graph_db.close()
    restarted = AppState(state_path)
    try:
        assert {(e.entity_type, e.external_id): e.entity_id for e in restarted.world_store.list_entities()} == keys
        assert {e.relation_id for e in restarted.world_store.list_relations()} == set(edges)
        assert restarted.graph_db.stats()["counts"] == previous
    finally:
        restarted.graph_db.close()


def test_orphan_and_foreign_graph_rows_cannot_reappear_as_valid_data(tmp_path):
    path = str(tmp_path / "graph.sqlite")
    with closing(SQLiteGraphDatabase(path)) as db:
        store = WorldStore(db)
        goal = store.register_entity("goal", "g", "Goal")
        run = store.register_entity("run", "r", "Run", metadata={"goal_id": "g"})
        edge = store.add_relation("has_run", goal.entity_id, run.entity_id)
        store.add_claim(Claim(run_id="r", goal_id="g", text="Storage only"))
        store.add_evidence(Evidence(run_id="r", goal_id="g", quote="Storage only"))
        snap = store.create_snapshot("r", "g")
        assert edge.relation_id in snap.relation_ids
    with closing(SQLiteGraphDatabase(path)) as db:
        other = WorldStore(db)
        other.restore_runs({"r": "other"})
        assert not other.list_claims() and not other.list_evidence()
        assert not other.list_entities() and not other.get_snapshot_for_run("r")
        restored = WorldStore(db)
        restored.restore_runs({"r": "g"})
        assert restored.get_snapshot_for_run("r") == snap
        assert restored.list_claims() == store.list_claims()
        assert restored.list_evidence() == store.list_evidence()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE graph_edges SET target_entity_id='missing' WHERE relation_id=?", (edge.relation_id,))
    with closing(SQLiteGraphDatabase(path)) as db:
        broken = WorldStore(db)
        broken.restore_runs({"r": "g"})
        assert not broken.get_snapshot_for_run("r") and not broken.list_relations()
