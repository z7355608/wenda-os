from typing import List

from backend.app.schemas.rag import RetrievedChunk


class Reranker:
    def rerank(self, query: str, chunks: List[RetrievedChunk]) -> List[RetrievedChunk]:
        seen_hashes = set()
        reranked = []
        for item in sorted(chunks, key=lambda chunk: chunk.score, reverse=True):
            fingerprint = self._fingerprint(item.chunk.text)
            score = item.score
            if fingerprint in seen_hashes:
                score = round(score * 0.7, 4)
            seen_hashes.add(fingerprint)
            reranked.append(item.model_copy(update={"score": score}))
        return sorted(reranked, key=lambda item: item.score, reverse=True)

    def _fingerprint(self, text: str) -> str:
        normalized = " ".join(text.lower().split())
        return normalized[:240]
