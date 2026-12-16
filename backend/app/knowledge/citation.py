from typing import List

from backend.app.rag_doctor.citation_builder import CitationBuilder
from backend.app.schemas.rag import Citation, RetrievedChunk
from backend.app.storage.file_store import FileStore


class KnowledgeCitationService:
    def __init__(self, file_store: FileStore) -> None:
        self.builder = CitationBuilder(file_store)

    def build(self, chunks: List[RetrievedChunk]) -> List[Citation]:
        return self.builder.build(chunks)
