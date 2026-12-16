from typing import List

from backend.app.knowledge.chunker import TextChunker
from backend.app.knowledge.parser import DocumentParser
from backend.app.schemas.document import Document, DocumentChunk, DocumentFileType
from backend.app.storage.file_store import FileStore


class IngestionService:
    def __init__(self, file_store: FileStore) -> None:
        self.file_store = file_store
        self.parser = DocumentParser()
        self.chunker = TextChunker()

    def ingest_text(
        self,
        knowledge_base_id: str,
        title: str,
        file_type: DocumentFileType,
        text: str,
        metadata: dict = None,
    ) -> Document:
        document = Document(
            knowledge_base_id=knowledge_base_id,
            title=title,
            file_type=file_type,
            source_path="upload://%s" % title,
            status="parsing",
            metadata=metadata or {},
        )
        chunks = self.chunker.chunk(document.document_id, text, section_title=title)
        return self.file_store.add_document(document, chunks)

    def ingest_bytes(
        self,
        knowledge_base_id: str,
        filename: str,
        content: bytes,
        content_type: str = "",
    ) -> Document:
        file_type = self._detect_type(filename)
        text = self.parser.parse_bytes(filename, content, content_type)
        return self.ingest_text(knowledge_base_id, filename, file_type, text)

    def reindex_document(
        self,
        document: Document,
        text: str,
        chunk_size: int = None,
        overlap: int = None,
        incremental: bool = True,
        force: bool = False,
    ) -> Document:
        chunker = self.chunker
        if chunk_size is not None or overlap is not None:
            chunker = TextChunker(
                chunk_size=chunk_size or self.chunker.chunk_size,
                overlap=overlap if overlap is not None else self.chunker.overlap,
            )
        document.status = "parsing"
        chunks = chunker.chunk(document.document_id, text, section_title=document.title)
        document.metadata = {
            **document.metadata,
            "last_reindex": {
                "chunk_size": chunker.chunk_size,
                "overlap": chunker.overlap,
                "chunk_count": len(chunks),
                "incremental": incremental,
                "force": force,
            },
        }
        return self.file_store.update_document(document, chunks, incremental=incremental, force=force)

    def chunks_for(self, document_id: str) -> List[DocumentChunk]:
        return self.file_store.get_chunks(document_id)

    def _detect_type(self, filename: str) -> DocumentFileType:
        suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
        if suffix in ("txt", "md", "pdf", "docx", "html"):
            return suffix  # type: ignore[return-value]
        return "txt"
