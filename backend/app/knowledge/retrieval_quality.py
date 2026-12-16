from backend.app.schemas.knowledge_base import RetrievalQualityReport, RetrievalQualityRequest
from backend.app.storage.file_store import FileStore
from backend.app.storage.vector_store import VectorStore


class RetrievalQualityReporter:
    def __init__(self, file_store: FileStore, vector_store: VectorStore) -> None:
        self.file_store = file_store
        self.vector_store = vector_store

    def report(
        self,
        knowledge_base_id: str,
        request: RetrievalQualityRequest,
    ) -> RetrievalQualityReport:
        retrieved = self.vector_store.search(
            request.query,
            [knowledge_base_id],
            top_k=request.top_k,
            retrieval_type=request.retrieval_type,
        )
        retrieved_ids = [item.chunk.chunk_id for item in retrieved]
        score_breakdown = {
            item.chunk.chunk_id: self.vector_store.score_breakdown(request.query, item.chunk.chunk_id, item.chunk.text, request.retrieval_type)
            for item in retrieved
        }
        expected = set(request.expected_chunk_ids)
        hit_count = len(expected & set(retrieved_ids)) if expected else 0
        recall = round(hit_count / len(expected), 4) if expected else None
        non_empty = sum(1 for item in retrieved if item.chunk.text.strip())
        coverage = round(non_empty / len(retrieved), 4) if retrieved else 0.0
        warnings = []
        recommendations = []
        if not retrieved:
            warnings.append("no_results")
            recommendations.append("check_query_terms_or_reindex")
        stale_document_ids = [
            document.document_id
            for document in self.file_store.list_documents(knowledge_base_id)
            if (self.file_store.get_active_index_version(document.document_id) is None)
            or document.metadata.get("content_hash") != self.file_store.get_active_index_version(document.document_id).content_hash
        ]
        if stale_document_ids:
            warnings.append("stale_indexes")
            recommendations.append("reindex_stale_documents")
        if expected and hit_count == 0:
            warnings.append("expected_chunks_not_retrieved")
            recommendations.append("review_chunking_or_add_synonyms")
        if coverage < 1.0:
            warnings.append("empty_retrieved_chunks")
            recommendations.append("review_parser_output")
        scores = {item.chunk.chunk_id: item.score for item in retrieved}
        return RetrievalQualityReport(
            knowledge_base_id=knowledge_base_id,
            query=request.query,
            retrieval_type=request.retrieval_type,
            adapter_used="hybrid" if request.retrieval_type == "hybrid" else request.retrieval_type,
            top_k=request.top_k,
            retrieved_chunk_ids=retrieved_ids,
            scores=scores,
            score_breakdown=score_breakdown,
            expected_chunk_ids=request.expected_chunk_ids,
            hit_count=hit_count,
            recall_at_k=recall,
            citation_coverage=coverage,
            citation_ready=bool(retrieved) and coverage >= 1.0,
            warnings=warnings,
            recommendations=recommendations,
        )
