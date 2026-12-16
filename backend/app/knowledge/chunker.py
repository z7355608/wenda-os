from typing import List, Optional

from backend.app.schemas.document import DocumentChunk


class TextChunker:
    def __init__(self, chunk_size: int = 900, overlap: int = 120) -> None:
        self.chunk_size = chunk_size
        self.overlap = overlap

    def chunk(self, document_id: str, text: str, section_title: Optional[str] = None) -> List[DocumentChunk]:
        clean = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        if not clean:
            return [
                DocumentChunk(
                    document_id=document_id,
                    section_title=section_title,
                    text="",
                    token_count=0,
                )
            ]
        chunks: List[DocumentChunk] = []
        start = 0
        while start < len(clean):
            end = min(start + self.chunk_size, len(clean))
            piece = clean[start:end]
            chunks.append(
                DocumentChunk(
                    document_id=document_id,
                    section_title=section_title,
                    text=piece,
                    token_count=max(1, len(piece) // 4),
                )
            )
            if end == len(clean):
                break
            start = max(0, end - self.overlap)
        return chunks
