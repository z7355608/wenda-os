import hashlib
import math
import re
from threading import RLock
from typing import Dict, List, Optional, Tuple

from backend.app.core.config import settings
from backend.app.core.time import utc_now
from backend.app.schemas.document import (
    ChunkDiffItem,
    ChunkDiffReport,
    ChunkIndexEntry,
    Document,
    DocumentChunk,
    DocumentIndexJob,
    DocumentIndexVersion,
    DocumentPurgeResult,
    ParserDiagnostic,
    VectorIndexRecord,
)
from backend.app.schemas.knowledge_base import KnowledgeBase
from backend.app.storage.persistent_store import SQLiteStateStore


class FileStore:
    """In-memory knowledge base, document, and chunk store."""

    def __init__(self, persistent_store: Optional[SQLiteStateStore] = None) -> None:
        self.persistent_store = persistent_store
        self._knowledge_bases: Dict[str, KnowledgeBase] = {}
        self._documents: Dict[str, Document] = {}
        self._deleted_documents: Dict[str, Document] = {}
        self._chunks_by_document: Dict[str, List[DocumentChunk]] = {}
        self._index_versions: Dict[str, DocumentIndexVersion] = {}
        self._index_versions_by_document: Dict[str, List[str]] = {}
        self._index_jobs: Dict[str, DocumentIndexJob] = {}
        self._parser_diagnostics: Dict[str, ParserDiagnostic] = {}
        self._diagnostics_by_document: Dict[str, List[str]] = {}
        self._chunk_index_entries: Dict[str, ChunkIndexEntry] = {}
        self._chunk_index_entries_by_document: Dict[str, List[str]] = {}
        self._vector_index_records: Dict[str, VectorIndexRecord] = {}
        self._vector_index_records_by_document: Dict[str, List[str]] = {}
        self._lock = RLock()
        self._hydrate()
        if settings.default_knowledge_base_id not in self._knowledge_bases:
            self._seed_default()

    def _hydrate(self) -> None:
        if self.persistent_store is None:
            return
        for payload in self.persistent_store.list_payloads("knowledge_base"):
            kb = KnowledgeBase.model_validate(payload)
            self._knowledge_bases[kb.knowledge_base_id] = kb
        for payload in self.persistent_store.list_payloads("document"):
            document = Document.model_validate(payload)
            if document.status == "deleted":
                self._deleted_documents[document.document_id] = document
            else:
                self._documents[document.document_id] = document
        for payload in self.persistent_store.list_payloads("document_chunk"):
            chunk = DocumentChunk.model_validate(payload)
            if chunk.document_id in self._documents:
                self._chunks_by_document.setdefault(chunk.document_id, []).append(chunk)
        for payload in self.persistent_store.list_payloads("document_index_version"):
            version = DocumentIndexVersion.model_validate(payload)
            self._index_versions[version.index_version_id] = version
            self._index_versions_by_document.setdefault(version.document_id, []).append(version.index_version_id)
        for payload in self.persistent_store.list_payloads("document_index_job"):
            job = DocumentIndexJob.model_validate(payload)
            self._index_jobs[job.index_job_id] = job
        for payload in self.persistent_store.list_payloads("parser_diagnostic"):
            diagnostic = ParserDiagnostic.model_validate(payload)
            self._parser_diagnostics[diagnostic.diagnostic_id] = diagnostic
            self._diagnostics_by_document.setdefault(diagnostic.document_id, []).append(diagnostic.diagnostic_id)
        for payload in self.persistent_store.list_payloads("chunk_index_entry"):
            entry = ChunkIndexEntry.model_validate(payload)
            self._chunk_index_entries[entry.chunk_index_entry_id] = entry
            self._chunk_index_entries_by_document.setdefault(entry.document_id, []).append(entry.chunk_index_entry_id)
        for payload in self.persistent_store.list_payloads("vector_index_record"):
            record = VectorIndexRecord.model_validate(payload)
            self._vector_index_records[record.vector_index_record_id] = record
            self._vector_index_records_by_document.setdefault(record.document_id, []).append(record.vector_index_record_id)

    def _seed_default(self) -> None:
        kb = KnowledgeBase(
            knowledge_base_id=settings.default_knowledge_base_id,
            name="Default Knowledge Base",
            description="Seeded local knowledge for the Wenda OS phase-1 loop.",
        )
        doc = Document(
            document_id="doc_seed_wenda_legacy_architecture",
            knowledge_base_id=kb.knowledge_base_id,
            title="Wenda legacy architecture seed",
            file_type="md",
            source_path="seed://wenda-legacy-architecture",
            status="indexed",
            metadata={"seed": True},
        )
        chunks = [
            DocumentChunk(
                chunk_id="chunk_seed_wenda_legacy_dna",
                document_id=doc.document_id,
                section_title="Legacy DNA",
                text=(
                    "旧版闻达的核心能力包括私有知识库检索、多模型适配、Auto JavaScript "
                    "脚本扩展、对话历史、内网部署和多用户使用。Legacy Wenda focused "
                    "on private knowledge retrieval, multiple model adapters, Auto scripts, "
                    "chat history, intranet deployment, and multi-user use."
                ),
                token_count=35,
            ),
            DocumentChunk(
                chunk_id="chunk_seed_wenda_modernization_risk",
                document_id=doc.document_id,
                section_title="Modernization risk",
                text=(
                    "旧架构过时点包括 Bottle 路由、FastAPI、WebSocket 聊天、前端 eval "
                    "执行 Auto 脚本和插件全局导入混在一起。Wenda OS should move "
                    "toward governed tools, auditable records, model-neutral gateways, "
                    "and bounded goal loops."
                ),
                token_count=40,
            ),
        ]
        self.add_knowledge_base(kb)
        self.add_document(doc, chunks)

    def add_knowledge_base(self, knowledge_base: KnowledgeBase) -> KnowledgeBase:
        with self._lock:
            self._knowledge_bases[knowledge_base.knowledge_base_id] = knowledge_base
        if self.persistent_store is not None:
            self.persistent_store.save_model(
                "knowledge_base",
                knowledge_base.knowledge_base_id,
                knowledge_base,
                status="active",
            )
        return knowledge_base

    def list_knowledge_bases(self) -> List[KnowledgeBase]:
        with self._lock:
            return sorted(
                self._knowledge_bases.values(),
                key=lambda item: item.created_at,
            )

    def get_knowledge_base(self, knowledge_base_id: str) -> Optional[KnowledgeBase]:
        with self._lock:
            return self._knowledge_bases.get(knowledge_base_id)

    def add_document(
        self,
        document: Document,
        chunks: List[DocumentChunk],
    ) -> Document:
        document.status = "indexed"
        document.updated_at = utc_now()
        chunks, version = self._index_document(document, chunks, incremental=False, force=True)
        with self._lock:
            self._documents[document.document_id] = document
            self._chunks_by_document[document.document_id] = chunks
        self._persist_document_with_chunks(document, chunks)
        return document

    def update_document(
        self,
        document: Document,
        chunks: Optional[List[DocumentChunk]] = None,
        incremental: bool = True,
        force: bool = False,
    ) -> Document:
        document.updated_at = utc_now()
        if chunks is not None:
            document.status = "indexed"
            chunks, version = self._index_document(document, chunks, incremental=incremental, force=force)
        with self._lock:
            self._documents[document.document_id] = document
            if chunks is not None:
                self._chunks_by_document[document.document_id] = chunks
        if chunks is None:
            chunks = self.get_chunks(document.document_id)
        self._persist_document_with_chunks(document, chunks)
        return document

    def replace_chunks(self, document_id: str, chunks: List[DocumentChunk]) -> None:
        with self._lock:
            document = self._documents.get(document_id)
        if document is not None:
            document.status = "indexed"
            document.updated_at = utc_now()
            chunks, version = self._index_document(document, chunks, incremental=False, force=True)
            with self._lock:
                self._chunks_by_document[document_id] = chunks
            self._persist_document_with_chunks(document, chunks)

    def delete_document(self, document_id: str) -> int:
        with self._lock:
            document = self._documents.pop(document_id, None)
            chunks = self._chunks_by_document.pop(document_id, [])
        if document is not None:
            document.status = "deleted"
            document.updated_at = utc_now()
            document.metadata = {**document.metadata, "deleted_chunk_count": len(chunks), "deleted_at": document.updated_at.isoformat()}
            self._deleted_documents[document.document_id] = document
            self._mark_document_index_inactive(document.document_id)
            if self.persistent_store is not None:
                self.persistent_store.save_model(
                    "document",
                    document.document_id,
                    document,
                    status="deleted",
                    workspace_id=str(document.metadata.get("workspace_id", "workspace_local_default")),
                    project_id=str(document.metadata.get("project_id", "project_default")),
                )
        return len(chunks)

    def get_deleted_document(self, document_id: str) -> Optional[Document]:
        with self._lock:
            return self._deleted_documents.get(document_id)

    def get_document(self, document_id: str) -> Optional[Document]:
        with self._lock:
            return self._documents.get(document_id)

    def list_documents(self, knowledge_base_id: Optional[str] = None) -> List[Document]:
        with self._lock:
            documents = list(self._documents.values())
        if knowledge_base_id:
            documents = [
                document for document in documents
                if document.knowledge_base_id == knowledge_base_id
            ]
        return sorted(documents, key=lambda item: item.created_at)

    def get_chunks(self, document_id: str) -> List[DocumentChunk]:
        with self._lock:
            return list(self._chunks_by_document.get(document_id, []))

    def get_active_index_version(self, document_id: str) -> Optional[DocumentIndexVersion]:
        versions = self.list_index_versions(document_id)
        for version in reversed(versions):
            if version.status == "active":
                return version
        return versions[-1] if versions else None

    def list_index_versions(self, document_id: str) -> List[DocumentIndexVersion]:
        with self._lock:
            ids = list(self._index_versions_by_document.get(document_id, []))
            versions = [self._index_versions[item] for item in ids if item in self._index_versions]
        return sorted(versions, key=lambda item: item.created_at)

    def list_parser_diagnostics(self, document_id: str) -> List[ParserDiagnostic]:
        with self._lock:
            ids = list(self._diagnostics_by_document.get(document_id, []))
            diagnostics = [self._parser_diagnostics[item] for item in ids if item in self._parser_diagnostics]
        return sorted(diagnostics, key=lambda item: item.created_at)

    def list_chunk_index_entries(self, document_id: str, active_only: bool = False) -> List[ChunkIndexEntry]:
        with self._lock:
            ids = list(self._chunk_index_entries_by_document.get(document_id, []))
            entries = [self._chunk_index_entries[item] for item in ids if item in self._chunk_index_entries]
        if active_only:
            entries = [entry for entry in entries if entry.status == "active"]
        return sorted(entries, key=lambda item: (item.created_at, item.position))

    def list_vector_index_records(self, document_id: str, active_only: bool = False) -> List[VectorIndexRecord]:
        with self._lock:
            ids = list(self._vector_index_records_by_document.get(document_id, []))
            records = [self._vector_index_records[item] for item in ids if item in self._vector_index_records]
        if active_only:
            records = [record for record in records if record.status == "active"]
        return sorted(records, key=lambda item: item.created_at)

    def get_chunk(self, chunk_id: str) -> Optional[DocumentChunk]:
        with self._lock:
            for chunks in self._chunks_by_document.values():
                for chunk in chunks:
                    if chunk.chunk_id == chunk_id:
                        return chunk
        return None

    def iter_chunks(self, knowledge_base_ids: List[str]) -> List[DocumentChunk]:
        with self._lock:
            # Keep equal-scoring passages in a reproducible order across process restarts.
            documents = sorted((d for d in self._documents.values() if d.knowledge_base_id in knowledge_base_ids),
                               key=lambda d: (d.created_at, d.document_id))
            return [chunk for d in documents for chunk in self._chunks_by_document.get(d.document_id, [])]

    def chunk_diff(self, document_id: str, left_version_id: str, right_version_id: str) -> ChunkDiffReport:
        left = self._index_versions[left_version_id]
        right = self._index_versions[right_version_id]
        left_entries = self._entries_for_version(document_id, left.index_version_id)
        right_entries = self._entries_for_version(document_id, right.index_version_id)
        left_by_position = {entry.position: entry for entry in left_entries}
        right_by_position = {entry.position: entry for entry in right_entries}
        added = []
        removed = []
        changed = []
        unchanged = []
        for position, entry in right_by_position.items():
            old = left_by_position.get(position)
            if old is None:
                added.append(self._diff_item(entry))
            elif old.text_hash == entry.text_hash:
                unchanged.append(self._diff_item(entry))
            else:
                changed.append({"left": self._diff_item(old), "right": self._diff_item(entry)})
        for position, entry in left_by_position.items():
            if position not in right_by_position:
                removed.append(self._diff_item(entry))
        return ChunkDiffReport(
            document_id=document_id,
            left_version_id=left.index_version_id,
            right_version_id=right.index_version_id,
            added=added,
            removed=removed,
            changed=changed,
            unchanged=unchanged,
            token_delta=sum(item.token_count for item in right_entries) - sum(item.token_count for item in left_entries),
        )

    def compact_knowledge_base(self, knowledge_base_id: str) -> Tuple[int, int, int, int]:
        document_ids = {
            document.document_id
            for document in list(self._documents.values()) + list(self._deleted_documents.values())
            if document.knowledge_base_id == knowledge_base_id
        }
        removed_chunks = 0
        removed_entries = 0
        removed_vectors = 0
        preserved_tombstones = sum(1 for doc_id in document_ids if doc_id in self._deleted_documents)
        for document_id in document_ids:
            chunks_before = len(self.get_chunks(document_id))
            if document_id in self._deleted_documents:
                with self._lock:
                    self._chunks_by_document.pop(document_id, None)
                if self.persistent_store is not None:
                    self.persistent_store.delete_document_chunks(document_id)
                removed_chunks += chunks_before
            removed_entries += self._purge_inactive_chunk_entries(document_id)
            removed_vectors += self._purge_inactive_vector_records(document_id)
        return removed_chunks, removed_entries, removed_vectors, preserved_tombstones

    def purge_deleted_document(self, document_id: str) -> DocumentPurgeResult:
        if document_id not in self._deleted_documents:
            return DocumentPurgeResult(document_id=document_id, purged=False)
        removed_chunks = len(self.get_chunks(document_id))
        tombstone = self._deleted_documents.get(document_id)
        if removed_chunks == 0 and tombstone is not None:
            removed_chunks = int(tombstone.metadata.get("deleted_chunk_count", 0))
        with self._lock:
            self._chunks_by_document.pop(document_id, None)
        if self.persistent_store is not None:
            self.persistent_store.delete_document_chunks(document_id)
        removed_entries = self._purge_inactive_chunk_entries(document_id, purge_all=True)
        removed_vectors = self._purge_inactive_vector_records(document_id, purge_all=True)
        return DocumentPurgeResult(
            document_id=document_id,
            purged=True,
            removed_chunk_count=removed_chunks,
            removed_index_entry_count=removed_entries,
            removed_vector_record_count=removed_vectors,
            tombstone_preserved=True,
        )

    def _persist_document_with_chunks(
        self,
        document: Document,
        chunks: List[DocumentChunk],
    ) -> None:
        if self.persistent_store is None:
            return
        self.persistent_store.delete_document_chunks(document.document_id)
        self.persistent_store.save_model(
            "document",
            document.document_id,
            document,
            status=document.status,
            workspace_id=str(document.metadata.get("workspace_id", "workspace_local_default")),
            project_id=str(document.metadata.get("project_id", "project_default")),
        )
        for chunk in chunks:
            self.persistent_store.save_model(
                "document_chunk",
                chunk.chunk_id,
                chunk,
                status="indexed",
            )

    def _index_document(
        self,
        document: Document,
        chunks: List[DocumentChunk],
        incremental: bool,
        force: bool,
    ) -> Tuple[List[DocumentChunk], DocumentIndexVersion]:
        previous_version = self.get_active_index_version(document.document_id)
        previous_chunks = self.get_chunks(document.document_id)
        previous_by_hash: Dict[str, List[DocumentChunk]] = {}
        for chunk in previous_chunks:
            previous_by_hash.setdefault(self._text_hash(chunk.text), []).append(chunk)
        used_previous = set()
        final_chunks: List[DocumentChunk] = []
        reused = 0
        changed = 0
        for position, chunk in enumerate(chunks):
            text_hash = self._text_hash(chunk.text)
            reusable = None
            if incremental and not force:
                for candidate in previous_by_hash.get(text_hash, []):
                    if candidate.chunk_id not in used_previous:
                        reusable = candidate
                        break
            if reusable is not None:
                used_previous.add(reusable.chunk_id)
                final_chunks.append(reusable)
                reused += 1
            else:
                final_chunks.append(chunk)
                changed += 1
        stale = max(len(previous_chunks) - reused, 0)
        content_hash = self._content_hash([chunk.text for chunk in final_chunks])
        version = DocumentIndexVersion(
            document_id=document.document_id,
            knowledge_base_id=document.knowledge_base_id,
            content_hash=content_hash,
            chunk_ids=[chunk.chunk_id for chunk in final_chunks],
            previous_version_id=previous_version.index_version_id if previous_version else None,
            reused_chunk_count=reused,
            changed_chunk_count=changed,
            stale_chunk_count=stale,
            incremental=incremental,
            force=force,
        )
        job = DocumentIndexJob(
            document_id=document.document_id,
            knowledge_base_id=document.knowledge_base_id,
            index_version_id=version.index_version_id,
            incremental=incremental,
            force=force,
        )
        diagnostic = self._build_parser_diagnostic(document, final_chunks)
        self._mark_document_index_inactive(document.document_id)
        entries = []
        vectors = []
        for position, chunk in enumerate(final_chunks):
            text_hash = self._text_hash(chunk.text)
            entry = ChunkIndexEntry(
                document_id=document.document_id,
                chunk_id=chunk.chunk_id,
                index_version_id=version.index_version_id,
                text_hash=text_hash,
                token_count=chunk.token_count,
                position=position,
                status="active",
            )
            vector = VectorIndexRecord(
                document_id=document.document_id,
                chunk_id=chunk.chunk_id,
                index_version_id=version.index_version_id,
                vector=self._hashed_vector(chunk.text),
                text_hash=text_hash,
                status="active",
            )
            entries.append(entry)
            vectors.append(vector)
            chunk.embedding_id = vector.vector_index_record_id
        document.metadata = {
            **document.metadata,
            "active_index_version_id": version.index_version_id,
            "content_hash": version.content_hash,
            "last_index_job_id": job.index_job_id,
        }
        self._store_index_artifacts(version, job, diagnostic, entries, vectors)
        return final_chunks, version

    def _store_index_artifacts(
        self,
        version: DocumentIndexVersion,
        job: DocumentIndexJob,
        diagnostic: ParserDiagnostic,
        entries: List[ChunkIndexEntry],
        vectors: List[VectorIndexRecord],
    ) -> None:
        with self._lock:
            self._index_versions[version.index_version_id] = version
            self._index_versions_by_document.setdefault(version.document_id, []).append(version.index_version_id)
            self._index_jobs[job.index_job_id] = job
            self._parser_diagnostics[diagnostic.diagnostic_id] = diagnostic
            self._diagnostics_by_document.setdefault(diagnostic.document_id, []).append(diagnostic.diagnostic_id)
            for entry in entries:
                self._chunk_index_entries[entry.chunk_index_entry_id] = entry
                self._chunk_index_entries_by_document.setdefault(entry.document_id, []).append(entry.chunk_index_entry_id)
            for vector in vectors:
                self._vector_index_records[vector.vector_index_record_id] = vector
                self._vector_index_records_by_document.setdefault(vector.document_id, []).append(vector.vector_index_record_id)
        if self.persistent_store is not None:
            self.persistent_store.save_model("document_index_version", version.index_version_id, version, status=version.status)
            self.persistent_store.save_model("document_index_job", job.index_job_id, job, status=job.status)
            self.persistent_store.save_model("parser_diagnostic", diagnostic.diagnostic_id, diagnostic, status="warning" if diagnostic.warnings else "ok")
            for entry in entries:
                self.persistent_store.save_model("chunk_index_entry", entry.chunk_index_entry_id, entry, status=entry.status)
            for vector in vectors:
                self.persistent_store.save_model("vector_index_record", vector.vector_index_record_id, vector, status=vector.status)

    def _mark_document_index_inactive(self, document_id: str) -> None:
        for version in self.list_index_versions(document_id):
            if version.status == "active":
                version.status = "inactive"
                if self.persistent_store is not None:
                    self.persistent_store.save_model("document_index_version", version.index_version_id, version, status=version.status)
        for entry in self.list_chunk_index_entries(document_id):
            if entry.status == "active":
                entry.status = "inactive"
                if self.persistent_store is not None:
                    self.persistent_store.save_model("chunk_index_entry", entry.chunk_index_entry_id, entry, status=entry.status)
        for record in self.list_vector_index_records(document_id):
            if record.status == "active":
                record.status = "inactive"
                if self.persistent_store is not None:
                    self.persistent_store.save_model("vector_index_record", record.vector_index_record_id, record, status=record.status)

    def _build_parser_diagnostic(self, document: Document, chunks: List[DocumentChunk]) -> ParserDiagnostic:
        text = "\n".join(chunk.text for chunk in chunks)
        warnings = []
        if not text.strip():
            warnings.append("empty_extraction")
        section_count = len({chunk.section_title for chunk in chunks if chunk.section_title})
        return ParserDiagnostic(
            document_id=document.document_id,
            file_type=document.file_type,
            extracted_char_count=len(text),
            empty_extraction=not bool(text.strip()),
            section_count=section_count or None,
            warnings=warnings,
        )

    def _entries_for_version(self, document_id: str, version_id: str) -> List[ChunkIndexEntry]:
        return [
            entry for entry in self.list_chunk_index_entries(document_id)
            if entry.index_version_id == version_id
        ]

    def _diff_item(self, entry: ChunkIndexEntry) -> ChunkDiffItem:
        return ChunkDiffItem(
            chunk_id=entry.chunk_id,
            text_hash=entry.text_hash,
            token_count=entry.token_count,
            position=entry.position,
        )

    def _purge_inactive_chunk_entries(self, document_id: str, purge_all: bool = False) -> int:
        removed = 0
        for entry in list(self.list_chunk_index_entries(document_id)):
            if purge_all or entry.status == "inactive":
                with self._lock:
                    self._chunk_index_entries.pop(entry.chunk_index_entry_id, None)
                    ids = self._chunk_index_entries_by_document.get(document_id, [])
                    if entry.chunk_index_entry_id in ids:
                        ids.remove(entry.chunk_index_entry_id)
                if self.persistent_store is not None:
                    self.persistent_store.delete_payload("chunk_index_entry", entry.chunk_index_entry_id)
                removed += 1
        return removed

    def _purge_inactive_vector_records(self, document_id: str, purge_all: bool = False) -> int:
        removed = 0
        for record in list(self.list_vector_index_records(document_id)):
            if purge_all or record.status == "inactive":
                with self._lock:
                    self._vector_index_records.pop(record.vector_index_record_id, None)
                    ids = self._vector_index_records_by_document.get(document_id, [])
                    if record.vector_index_record_id in ids:
                        ids.remove(record.vector_index_record_id)
                if self.persistent_store is not None:
                    self.persistent_store.delete_payload("vector_index_record", record.vector_index_record_id)
                removed += 1
        return removed

    def _text_hash(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _content_hash(self, chunks: List[str]) -> str:
        return hashlib.sha256("\n---chunk---\n".join(chunks).encode("utf-8")).hexdigest()

    def _hashed_vector(self, text: str, dims: int = 32) -> List[float]:
        vector = [0.0 for _ in range(dims)]
        tokens = re.findall(r"[\w\u4e00-\u9fff]+", text.lower())
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            vector[digest[0] % dims] += 1.0 if digest[1] % 2 == 0 else -1.0
        norm = math.sqrt(sum(item * item for item in vector))
        if norm:
            vector = [round(item / norm, 6) for item in vector]
        return vector
