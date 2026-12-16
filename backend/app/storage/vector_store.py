import hashlib
import math
import re
from typing import List

from backend.app.core.config import settings
from backend.app.schemas.rag import RetrievedChunk
from backend.app.storage.file_store import FileStore


class VectorStore:
    """Keyword-like retrieval placeholder with a vector-store-shaped boundary."""

    def __init__(self, file_store: FileStore) -> None:
        self.file_store = file_store

    def search(
        self,
        query: str,
        knowledge_base_ids: List[str],
        top_k: int = 5,
        retrieval_type: str = "hybrid",
    ) -> List[RetrievedChunk]:
        chunks = self.file_store.iter_chunks(knowledge_base_ids)
        scored = [
            RetrievedChunk(chunk=chunk, score=self._score_chunk(query, chunk.chunk_id, chunk.text, retrieval_type))
            for chunk in chunks
        ]
        scored.sort(key=lambda item: item.score, reverse=True)
        hits = [item for item in scored if item.score > 0][:top_k]
        return hits if settings.phase1 or hits else scored[:top_k]

    def adapter_status(self) -> dict:
        return {
            "keyword": "implemented",
            "sqlite_local": "implemented",
            "vector": "implemented_sqlite_local",
            "hybrid": "implemented",
            "faiss": "planned",
            "qdrant": "planned",
        }

    def _score(self, query: str, text: str, retrieval_type: str = "hybrid") -> float:
        if retrieval_type == "keyword":
            return self._keyword_score(query, text)
        if retrieval_type == "vector":
            return self._hash_vector_score(query, text)
        keyword = self._keyword_score(query, text)
        vector = self._hash_vector_score(query, text)
        return round(min((keyword * 0.7) + (vector * 0.3), 1.0), 4)

    def _score_chunk(self, query: str, chunk_id: str, text: str, retrieval_type: str = "hybrid") -> float:
        if settings.phase1 and retrieval_type == "keyword":
            terms = set(re.findall(r"[a-z0-9_]+", query.lower()))
            terms.update(re.findall(r"(?=([\u3400-\u9fff]{2}))", query))
            terms.difference_update({"请根", "根据", "据文", "文档", "资料", "分析", "项目", "证据", "引用"})
            words = set(re.findall(r"[a-z0-9_]+", text.lower()))
            words.update(re.findall(r"(?=([\u3400-\u9fff]{2}))", text))
            return round(len(terms & words) / max(len(terms), 1), 4)
        return self.score_breakdown(query, chunk_id, text, retrieval_type)["final"]

    def score_breakdown(self, query: str, chunk_id: str, text: str, retrieval_type: str = "hybrid") -> dict:
        keyword = self._keyword_score(query, text)
        vector = self._sqlite_local_vector_score(query, chunk_id, text)
        if retrieval_type == "keyword":
            final = keyword
        elif retrieval_type == "vector":
            final = vector
        else:
            final = round(min((keyword * 0.7) + (vector * 0.3), 1.0), 4)
        return {"keyword": keyword, "sqlite_local": vector, "final": final}

    def _keyword_score(self, query: str, text: str) -> float:
        normalized_query = query.lower()
        normalized_text = text.lower()
        query_terms = set(re.findall(r"[a-z0-9_]+", normalized_query))
        text_terms = set(re.findall(r"[a-z0-9_]+", normalized_text))
        term_score = len(query_terms & text_terms) / max(len(query_terms), 1)
        char_set = set(normalized_query.replace(" ", ""))
        text_char_set = set(normalized_text.replace(" ", ""))
        char_score = len(char_set & text_char_set) / max(len(char_set), 1)
        substring_bonus = 0.2 if normalized_query and normalized_query in normalized_text else 0.0
        return round(min(term_score + char_score + substring_bonus, 1.0), 4)

    def _hash_vector_score(self, query: str, text: str) -> float:
        return self._cosine(self._hashed_vector(query), self._hashed_vector(text))

    def _sqlite_local_vector_score(self, query: str, chunk_id: str, text: str) -> float:
        query_vector = self._hashed_vector(query)
        for document in self.file_store.list_documents():
            for record in self.file_store.list_vector_index_records(document.document_id, active_only=True):
                if record.chunk_id == chunk_id:
                    return self._cosine(query_vector, record.vector)
        return self._cosine(query_vector, self._hashed_vector(text))

    def _cosine(self, q_vec: List[float], t_vec: List[float]) -> float:
        dot = sum(q * t for q, t in zip(q_vec, t_vec))
        q_norm = math.sqrt(sum(q * q for q in q_vec))
        t_norm = math.sqrt(sum(t * t for t in t_vec))
        if q_norm == 0 or t_norm == 0:
            return 0.0
        return round(max(dot / (q_norm * t_norm), 0.0), 4)

    def _hashed_vector(self, text: str, dims: int = 32) -> List[float]:
        vector = [0.0 for _ in range(dims)]
        tokens = re.findall(r"[\w\u4e00-\u9fff]+", text.lower())
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = digest[0] % dims
            sign = 1.0 if digest[1] % 2 == 0 else -1.0
            vector[index] += sign
        return vector
