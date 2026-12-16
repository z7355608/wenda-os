from backend.app.rag_doctor.citation_builder import CitationBuilder
from backend.app.schemas.rag import RetrievedChunk
from backend.app.storage.file_store import FileStore


def test_citation_builder_outputs_chunk_references() -> None:
    file_store = FileStore()
    document = file_store.list_documents("kb_default")[0]
    chunk = file_store.get_chunks(document.document_id)[0]

    citations = CitationBuilder(file_store).build(
        [RetrievedChunk(chunk=chunk, score=0.9)]
    )

    assert len(citations) == 1
    assert citations[0].document_id == document.document_id
    assert citations[0].chunk_id == chunk.chunk_id
    assert citations[0].title == document.title
    assert citations[0].snippet
