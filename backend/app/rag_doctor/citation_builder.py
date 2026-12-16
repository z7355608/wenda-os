import re
from typing import List

from backend.app.schemas.rag import Citation, RetrievedChunk
from backend.app.storage.file_store import FileStore


def excerpt(text: str, query: str = "") -> str:
    """Pick a contiguous passage near a query term, including hits late in a chunk."""
    if not query:
        return text.strip()[:240]
    terms = set(re.findall(r"(?=([\u3400-\u9fff]{2}))", query))
    terms.update(re.findall(r"[a-zA-Z0-9_]+", query))
    best, start, end = 0, 0, 240
    for match in re.finditer(r"[^\n。！？!?]+[。！？!?]?", text):
        line = match.group()
        hits = [line.lower().find(term.lower()) for term in terms]
        hits = [hit for hit in hits if hit >= 0]
        if len(hits) > best:
            best, start = len(hits), match.start() + max(0, min(hits) - 60)
            end = min(match.end(), start + 240)
    return text[start:end].strip()


class CitationBuilder:
    def __init__(self, file_store: FileStore) -> None:
        self.file_store = file_store

    def build(self, chunks: List[RetrievedChunk], query: str = "", *, full_passage: bool = False) -> List[Citation]:
        citations: List[Citation] = []
        for item in chunks:
            document = self.file_store.get_document(item.chunk.document_id)
            title = document.title if document else item.source_title or item.chunk.document_id
            snippet = item.chunk.text if full_passage else excerpt(item.chunk.text, query)
            citations.append(
                Citation(
                    chunk_id=item.chunk.chunk_id,
                    document_id=item.chunk.document_id,
                    title=title,
                    snippet=snippet,
                    score=item.score,
                )
            )
        return citations
