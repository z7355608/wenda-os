from backend.app.schemas.knowledge_base import KnowledgeBaseHealthReport

from backend.app.storage.file_store import FileStore


class KnowledgeHealthChecker:
    def __init__(self, file_store: FileStore) -> None:
        self.file_store = file_store

    def check(self, knowledge_base_id: str) -> KnowledgeBaseHealthReport:
        documents = self.file_store.list_documents(knowledge_base_id)
        chunks = []
        for document in documents:
            chunks.extend(self.file_store.get_chunks(document.document_id))
        chunk_count = len(chunks)
        empty_chunk_count = sum(1 for chunk in chunks if not chunk.text.strip())
        total_tokens = sum(chunk.token_count for chunk in chunks)
        embedding_count = sum(1 for chunk in chunks if chunk.embedding_id)
        indexed_document_count = sum(1 for document in documents if document.status == "indexed")
        failed_document_count = sum(1 for document in documents if document.status == "failed")
        stale_index_count = 0
        parser_warning_count = 0
        compaction_candidate_count = 0
        seen_texts = set()
        duplicate_chunk_count = 0
        for document in documents:
            active_version = self.file_store.get_active_index_version(document.document_id)
            if active_version is None or document.metadata.get("content_hash") != active_version.content_hash:
                stale_index_count += 1
            parser_warning_count += sum(1 for item in self.file_store.list_parser_diagnostics(document.document_id) if item.warnings or item.parse_errors)
            compaction_candidate_count += sum(1 for item in self.file_store.list_chunk_index_entries(document.document_id) if item.status == "inactive")
        for chunk in chunks:
            normalized = " ".join(chunk.text.split()).lower()
            if normalized in seen_texts:
                duplicate_chunk_count += 1
            seen_texts.add(normalized)
        warnings = []
        recommendations = []
        if not documents:
            warnings.append("no_documents")
            recommendations.append("upload_or_import_documents")
        if documents and chunk_count == 0:
            warnings.append("no_chunks_indexed")
            recommendations.append("reindex_documents")
        if empty_chunk_count:
            warnings.append("empty_chunks_present")
            recommendations.append("review_parser_output")
        if failed_document_count:
            warnings.append("failed_documents_present")
            recommendations.append("inspect_failed_document_metadata")
        if chunk_count and total_tokens / chunk_count > 1200:
            warnings.append("large_average_chunk_size")
            recommendations.append("reduce_chunk_size_or_overlap")
        if chunk_count and embedding_count == 0:
            warnings.append("no_embeddings")
            recommendations.append("enable_vector_adapter_when_ready")
        if stale_index_count:
            warnings.append("stale_indexes")
            recommendations.append("reindex_stale_documents")
        if parser_warning_count:
            warnings.append("parser_diagnostics_present")
            recommendations.append("review_parser_diagnostics")
        if duplicate_chunk_count:
            warnings.append("duplicate_chunks_present")
            recommendations.append("review_chunking_strategy")
        if compaction_candidate_count:
            warnings.append("compaction_candidates_present")
            recommendations.append("run_index_compaction")
        status = "healthy" if not warnings else "warning"
        if not documents or failed_document_count == len(documents):
            status = "unhealthy"
        return KnowledgeBaseHealthReport(
            knowledge_base_id=knowledge_base_id,
            status=status,
            document_count=len(documents),
            indexed_document_count=indexed_document_count,
            failed_document_count=failed_document_count,
            chunk_count=chunk_count,
            empty_chunk_count=empty_chunk_count,
            total_tokens=total_tokens,
            average_chunk_tokens=round(total_tokens / chunk_count, 2) if chunk_count else 0.0,
            embedding_coverage=round(embedding_count / chunk_count, 4) if chunk_count else 0.0,
            stale_index_count=stale_index_count,
            duplicate_chunk_count=duplicate_chunk_count,
            parser_warning_count=parser_warning_count,
            compaction_candidate_count=compaction_candidate_count,
            warnings=warnings,
            recommendations=recommendations,
        )
