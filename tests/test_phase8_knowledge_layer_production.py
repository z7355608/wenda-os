from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from backend.app.knowledge.ingestion import IngestionService
from backend.app.main import create_app
from backend.app.schemas.knowledge_base import KnowledgeBase
from backend.app.storage.db import AppState


def test_knowledge_documents_chunks_survive_appstate_restart() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_path = "%s/state.sqlite3" % tmp_dir
        state = AppState(state_db_path=db_path)
        kb = state.file_store.add_knowledge_base(KnowledgeBase(name="Durable KB"))
        state.register_knowledge_base(kb)
        document = IngestionService(state.file_store).ingest_text(
            kb.knowledge_base_id,
            "durable.md",
            "md",
            "Durable knowledge chunks should survive restart.",
        )
        state.register_document(document)
        chunks = state.file_store.get_chunks(document.document_id)

        restarted = AppState(state_db_path=db_path)

        restored = restarted.file_store.get_document(document.document_id)
        restored_chunks = restarted.file_store.get_chunks(document.document_id)
        assert restored is not None
        assert restored.title == "durable.md"
        assert [chunk.chunk_id for chunk in restored_chunks] == [chunk.chunk_id for chunk in chunks]
        assert restarted.file_store.get_active_index_version(document.document_id) is not None
        assert restarted.file_store.list_parser_diagnostics(document.document_id)
        assert restarted.file_store.list_vector_index_records(document.document_id, active_only=True)


def test_document_update_reindex_delete_and_index_status_api() -> None:
    client = TestClient(create_app())
    kb = client.post("/api/knowledge-bases", json={"name": "Phase 8 KB"}).json()
    uploaded = client.post(
        "/api/documents/upload",
        data={
            "knowledge_base_id": kb["knowledge_base_id"],
            "text": "Wenda OS knowledge production supports update delete and reindex.",
        },
    ).json()

    updated = client.patch(
        "/api/documents/%s" % uploaded["document_id"],
        json={
            "title": "phase8-updated.txt",
            "text": "Updated Wenda OS document with hybrid retrieval and health reports.",
            "metadata": {"phase": "8"},
        },
    ).json()
    status = client.get("/api/documents/%s/index-status" % uploaded["document_id"]).json()
    reindexed = client.post(
        "/api/documents/%s/reindex" % uploaded["document_id"],
        json={"text": "Reindexed Wenda OS document with smaller chunks.", "chunk_size": 20, "overlap": 0},
    ).json()
    chunks = client.get("/api/documents/%s/chunks" % uploaded["document_id"]).json()
    deleted = client.delete("/api/documents/%s" % uploaded["document_id"]).json()
    missing = client.get("/api/documents/%s" % uploaded["document_id"])

    assert updated["title"] == "phase8-updated.txt"
    assert updated["metadata"]["phase"] == "8"
    assert status["status"] == "indexed"
    assert status["chunk_count"] >= 1
    assert reindexed["metadata"]["last_reindex"]["chunk_size"] == 20
    assert len(chunks) >= 2
    assert deleted["deleted"] is True
    assert deleted["removed_chunk_count"] >= 1
    assert missing.status_code == 404


def test_knowledge_base_health_retrieval_report_and_adapter_status() -> None:
    client = TestClient(create_app())
    kb = client.post("/api/knowledge-bases", json={"name": "Phase 8 Retrieval KB"}).json()
    document = client.post(
        "/api/documents/upload",
        data={
            "knowledge_base_id": kb["knowledge_base_id"],
            "text": "Hybrid retrieval combines keyword matching with deterministic local vector scoring.",
        },
    ).json()
    chunks = client.get("/api/documents/%s/chunks" % document["document_id"]).json()

    health = client.get("/api/knowledge-bases/%s/health" % kb["knowledge_base_id"]).json()
    report = client.post(
        "/api/knowledge-bases/%s/retrieval-report" % kb["knowledge_base_id"],
        json={
            "query": "hybrid retrieval keyword vector",
            "top_k": 3,
            "retrieval_type": "hybrid",
            "expected_chunk_ids": [chunks[0]["chunk_id"]],
        },
    ).json()
    adapters = client.get("/api/knowledge-bases/%s/vector-adapters" % kb["knowledge_base_id"]).json()
    documents = client.get("/api/knowledge-bases/%s/documents" % kb["knowledge_base_id"]).json()

    assert health["document_count"] >= 1
    assert health["chunk_count"] >= 1
    assert health["embedding_coverage"] == 1.0
    assert report["hit_count"] >= 1
    assert report["recall_at_k"] == 1.0
    assert report["citation_coverage"] == 1.0
    assert adapters["adapters"]["keyword"] == "implemented"
    assert adapters["adapters"]["qdrant"] == "planned"
    assert any(item["document_id"] == document["document_id"] for item in documents)


def test_incremental_reindex_chunk_diff_and_force_reindex() -> None:
    client = TestClient(create_app())
    kb = client.post("/api/knowledge-bases", json={"name": "Phase 8 Incremental KB"}).json()
    uploaded = client.post(
        "/api/documents/upload",
        data={
            "knowledge_base_id": kb["knowledge_base_id"],
            "text": "alpha stable segment\nbeta stable segment",
        },
    ).json()
    client.post(
        "/api/documents/%s/reindex" % uploaded["document_id"],
        json={"text": "alpha stable segment\nbeta stable segment", "chunk_size": 24, "overlap": 0},
    )
    first_status = client.get("/api/documents/%s/index-status" % uploaded["document_id"]).json()

    incremental = client.post(
        "/api/documents/%s/reindex" % uploaded["document_id"],
        json={
            "text": "alpha stable segment\nbeta stable segment\ngamma new segment",
            "chunk_size": 24,
            "overlap": 0,
            "incremental": True,
            "force": False,
        },
    ).json()
    second_status = client.get("/api/documents/%s/index-status" % uploaded["document_id"]).json()
    diff = client.get(
        "/api/documents/%s/chunk-diff" % uploaded["document_id"],
        params={
            "left_version_id": first_status["active_index_version_id"],
            "right_version_id": second_status["active_index_version_id"],
        },
    ).json()
    forced = client.post(
        "/api/documents/%s/reindex" % uploaded["document_id"],
        json={"text": "alpha stable segment\nbeta stable segment\ngamma new segment", "force": True},
    ).json()
    force_status = client.get("/api/documents/%s/index-status" % uploaded["document_id"]).json()

    assert incremental["metadata"]["last_reindex"]["incremental"] is True
    assert second_status["active_index_version_id"] != first_status["active_index_version_id"]
    assert second_status["reused_chunk_count"] >= 1
    assert second_status["changed_chunk_count"] >= 1
    assert diff["added"] or diff["changed"]
    assert force_status["changed_chunk_count"] >= 1
    assert force_status["reused_chunk_count"] == 0


def test_parser_diagnostics_empty_parse_and_kb_compaction_after_purge() -> None:
    client = TestClient(create_app())
    kb = client.post("/api/knowledge-bases", json={"name": "Phase 8 Diagnostics KB"}).json()
    uploaded = client.post(
        "/api/documents/upload",
        files={"file": ("empty.txt", b"", "text/plain")},
        data={"knowledge_base_id": kb["knowledge_base_id"]},
    ).json()
    diagnostics = client.get("/api/documents/%s/diagnostics" % uploaded["document_id"]).json()
    health = client.get("/api/knowledge-bases/%s/health" % kb["knowledge_base_id"]).json()
    deleted = client.delete("/api/documents/%s" % uploaded["document_id"]).json()
    purge = client.post("/api/documents/%s/purge" % uploaded["document_id"]).json()
    compact = client.post("/api/knowledge-bases/%s/index/compact" % kb["knowledge_base_id"]).json()

    assert diagnostics
    assert diagnostics[-1]["empty_extraction"] is True
    assert "parser_diagnostics_present" in health["warnings"]
    assert deleted["deleted"] is True
    assert purge["purged"] is True
    assert purge["tombstone_preserved"] is True
    assert compact["compacted"] is True


def test_kb_index_status_sqlite_local_adapter_and_retrieval_eval_records_world_graph() -> None:
    client = TestClient(create_app())
    kb = client.post("/api/knowledge-bases", json={"name": "Phase 8 Eval KB"}).json()
    document = client.post(
        "/api/documents/upload",
        data={
            "knowledge_base_id": kb["knowledge_base_id"],
            "text": "sqlite local vector index supports hybrid retrieval evaluation",
        },
    ).json()
    chunks = client.get("/api/documents/%s/chunks" % document["document_id"]).json()

    index_status = client.get("/api/knowledge-bases/%s/index-status" % kb["knowledge_base_id"]).json()
    adapters = client.get("/api/knowledge-bases/%s/vector-adapters" % kb["knowledge_base_id"]).json()
    report = client.post(
        "/api/knowledge-bases/%s/retrieval-report" % kb["knowledge_base_id"],
        json={"query": "sqlite local vector hybrid", "expected_chunk_ids": [chunks[0]["chunk_id"]]},
    ).json()
    eval_run = client.post(
        "/api/knowledge-bases/%s/retrieval-evals" % kb["knowledge_base_id"],
        json={
            "name": "sqlite local retrieval eval",
            "query": "sqlite local vector hybrid",
            "expected_chunk_ids": [chunks[0]["chunk_id"]],
            "top_k": 5,
            "min_recall_at_k": 0.5,
            "min_citation_coverage": 0.5,
        },
    ).json()
    evals = client.get("/api/knowledge-bases/%s/retrieval-evals" % kb["knowledge_base_id"]).json()
    fetched = client.get(
        "/api/knowledge-bases/%s/retrieval-evals/%s" % (kb["knowledge_base_id"], eval_run["eval_run_id"])
    ).json()
    records = client.get("/api/runs/%s/records" % eval_run["run_id"]).json()
    world_graph = client.get("/api/world/runs/%s/graph" % eval_run["run_id"]).json()

    assert index_status["active_index_version_count"] >= 1
    assert adapters["adapters"]["sqlite_local"] == "implemented"
    assert report["adapter_used"] == "hybrid"
    assert report["score_breakdown"]
    assert report["citation_ready"] is True
    assert eval_run["passed"] is True
    assert any(item["eval_run_id"] == eval_run["eval_run_id"] for item in evals)
    assert fetched["eval_run_id"] == eval_run["eval_run_id"]
    assert any(record["record_id"] == eval_run["record_id"] for record in records)
    assert "retrieval_eval_run" in {entity["entity_type"] for entity in world_graph["entities"]}


def test_legacy_paths_still_exist_after_phase8() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (root / relative_path).exists()
