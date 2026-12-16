# Phase 8: Knowledge Layer Production

Phase 8 upgrades the Knowledge Layer from upload-and-search MVP to a local-first knowledge base that can be maintained, reindexed, diagnosed, evaluated, and cleaned up over time.

It does not introduce external vector database dependencies by default. It keeps tests local, deterministic, and network-free.

## Implemented

- Durable knowledge base, document, and chunk persistence through the existing SQLite JSON state store.
- Durable index metadata for `DocumentIndexVersion`, `DocumentIndexJob`, `ChunkIndexEntry`, `VectorIndexRecord`, and content hashes.
- Document update API with optional text reindex.
- Document delete API using tombstone semantics, inactive chunk/index entries, and retrieval exclusion.
- Explicit document purge API for inactive chunks and index metadata while preserving document tombstones.
- Incremental document reindex by content hash, with unchanged chunk reuse and inactive old index entries.
- Force reindex path that replaces active chunk/index entries.
- Document index status API with active index version, content hash, reused/changed/stale counts, and warnings.
- Parser diagnostics for uploaded and reindexed documents, including extracted character count, empty extraction warnings, parse errors, and section hints where available.
- Chunk diff between index versions with added, removed, changed, unchanged chunks, text hashes, and token delta.
- Knowledge base index status API.
- Knowledge base compaction API for inactive chunk and index entries.
- Knowledge base document listing API.
- KnowledgeHealthChecker with real rules for:
  - missing documents;
  - missing chunks;
  - failed documents;
  - empty chunks;
  - large average chunk size;
  - embedding coverage.
  - parser diagnostics;
  - stale indexes;
  - duplicate chunks;
  - compaction recommendations.
- RetrievalQualityReport with:
  - retrieved chunk ids;
  - score map;
  - adapter used;
  - per-adapter score breakdown;
  - expected chunk hit count;
  - recall@k;
  - citation coverage;
  - citation readiness;
  - stale-index and empty-result diagnosis;
  - warnings and recommendations.
- Hybrid retrieval boundary:
  - keyword score implemented;
  - `sqlite_local` deterministic local vector score implemented with persisted `VectorIndexRecord` rows;
  - hybrid score combines keyword and hash-vector scores.
- Rule-based reranker with score normalization and duplicate/near-duplicate penalty.
- Vector adapter status API that marks FAISS and Qdrant as planned.
- Retrieval eval API with `RetrievalEvalCase` and `RetrievalEvalRun`, linked to run records and WorldGraph.
- Failed retrieval evals write failure records; passed evals write verification records.

## APIs

- `GET /api/knowledge-bases/{knowledge_base_id}/documents`
- `GET /api/knowledge-bases/{knowledge_base_id}/health`
- `POST /api/knowledge-bases/{knowledge_base_id}/retrieval-report`
- `GET /api/knowledge-bases/{knowledge_base_id}/vector-adapters`
- `GET /api/knowledge-bases/{knowledge_base_id}/index-status`
- `POST /api/knowledge-bases/{knowledge_base_id}/index/compact`
- `POST /api/knowledge-bases/{knowledge_base_id}/retrieval-evals`
- `GET /api/knowledge-bases/{knowledge_base_id}/retrieval-evals`
- `GET /api/knowledge-bases/{knowledge_base_id}/retrieval-evals/{eval_run_id}`
- `PATCH /api/documents/{document_id}`
- `POST /api/documents/{document_id}/reindex`
- `DELETE /api/documents/{document_id}`
- `GET /api/documents/{document_id}/index-status`
- `GET /api/documents/{document_id}/diagnostics`
- `GET /api/documents/{document_id}/chunk-diff?left_version_id=&right_version_id=`
- `POST /api/documents/{document_id}/purge`

## Placeholder

- `sqlite_local` vector scoring is deterministic and local, but not a semantic embedding model.
- Rule-based reranking is implemented, but not a learned reranker.
- No FAISS or Qdrant dependency is loaded by default.
- Delete and purge are logical/local store cleanup operations. They do not claim forensic secure wipe semantics.

## Planned

- Real vector DB adapters: SQLite vector extension, FAISS, Qdrant.
- Learned embedding and reranker adapters.
- Rich parser diagnostics for PDF/DOCX page layout and structured section extraction.
- Backup-aware purge and exportable tombstone audit reports.
- Retrieval eval suites, regression orchestration, model comparison, and knowledge update regression in Phase 9.
