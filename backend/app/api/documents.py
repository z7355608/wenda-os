from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from backend.app.api.dependencies import get_ingestion_service, get_state
from backend.app.schemas.document import (
    Document,
    DocumentChunk,
    DocumentDeleteResult,
    DocumentIndexStatus,
    DocumentPurgeResult,
    DocumentReindexRequest,
    DocumentUpdateRequest,
    ChunkDiffReport,
    ParserDiagnostic,
)

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload", response_model=Document)
async def upload_document(
    knowledge_base_id: str = Form("kb_default"),
    text: str = Form(""),
    file: UploadFile = File(None),
) -> Document:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    ingestion = get_ingestion_service(state)
    if file is not None:
        content = await file.read()
        document = ingestion.ingest_bytes(
            knowledge_base_id=knowledge_base_id,
            filename=file.filename or "uploaded.txt",
            content=content,
            content_type=file.content_type or "",
        )
        state.register_document(document)
        return document
    if text.strip():
        document = ingestion.ingest_text(
            knowledge_base_id=knowledge_base_id,
            title="inline-upload.txt",
            file_type="txt",
            text=text,
        )
        state.register_document(document)
        return document
    raise HTTPException(status_code=400, detail="file or text is required")


@router.get("/{document_id}", response_model=Document)
async def get_document(document_id: str) -> Document:
    document = get_state().file_store.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    return document


@router.patch("/{document_id}", response_model=Document)
async def update_document(document_id: str, request: DocumentUpdateRequest) -> Document:
    state = get_state()
    document = state.file_store.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    if request.title is not None:
        document.title = request.title
    if request.metadata:
        document.metadata = {**document.metadata, **request.metadata}
    if request.text is not None:
        document = get_ingestion_service(state).reindex_document(document, request.text)
    else:
        document = state.file_store.update_document(document)
    state.register_document(document)
    return document


@router.post("/{document_id}/reindex", response_model=Document)
async def reindex_document(document_id: str, request: DocumentReindexRequest = DocumentReindexRequest()) -> Document:
    state = get_state()
    document = state.file_store.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    text = request.text
    if text is None:
        text = "\n".join(chunk.text for chunk in state.file_store.get_chunks(document_id))
    document = get_ingestion_service(state).reindex_document(
        document,
        text,
        chunk_size=request.chunk_size,
        overlap=request.overlap,
        incremental=request.incremental,
        force=request.force,
    )
    state.register_document(document)
    return document


@router.delete("/{document_id}", response_model=DocumentDeleteResult)
async def delete_document(document_id: str) -> DocumentDeleteResult:
    state = get_state()
    document = state.file_store.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    removed = state.file_store.delete_document(document_id)
    state.world_store.register_entity(
        "document",
        document_id,
        document.title,
        state="deleted",
        metadata={**document.model_dump(mode="json"), "deleted": True},
    )
    return DocumentDeleteResult(document_id=document_id, deleted=True, removed_chunk_count=removed)


@router.post("/{document_id}/purge", response_model=DocumentPurgeResult)
async def purge_document(document_id: str) -> DocumentPurgeResult:
    state = get_state()
    if state.file_store.get_deleted_document(document_id) is None:
        raise HTTPException(status_code=404, detail="deleted document tombstone not found")
    return state.file_store.purge_deleted_document(document_id)


@router.get("/{document_id}/index-status", response_model=DocumentIndexStatus)
async def get_document_index_status(document_id: str) -> DocumentIndexStatus:
    document = get_state().file_store.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    chunks = get_state().file_store.get_chunks(document_id)
    token_count = sum(chunk.token_count for chunk in chunks)
    embedding_count = sum(1 for chunk in chunks if chunk.embedding_id)
    warnings = []
    if not chunks:
        warnings.append("no_chunks_indexed")
    if chunks and embedding_count == 0:
        warnings.append("no_embeddings")
    active_version = get_state().file_store.get_active_index_version(document_id)
    return DocumentIndexStatus(
        document_id=document.document_id,
        status=document.status,
        chunk_count=len(chunks),
        token_count=token_count,
        embedding_coverage=round(embedding_count / len(chunks), 4) if chunks else 0.0,
        last_indexed_at=document.updated_at,
        active_index_version_id=active_version.index_version_id if active_version else None,
        content_hash=active_version.content_hash if active_version else None,
        reused_chunk_count=active_version.reused_chunk_count if active_version else 0,
        changed_chunk_count=active_version.changed_chunk_count if active_version else 0,
        stale_chunk_count=active_version.stale_chunk_count if active_version else 0,
        warnings=warnings,
    )


@router.get("/{document_id}/diagnostics", response_model=list[ParserDiagnostic])
async def get_document_diagnostics(document_id: str) -> list[ParserDiagnostic]:
    state = get_state()
    if state.file_store.get_document(document_id) is None and state.file_store.get_deleted_document(document_id) is None:
        raise HTTPException(status_code=404, detail="document not found")
    return state.file_store.list_parser_diagnostics(document_id)


@router.get("/{document_id}/chunk-diff", response_model=ChunkDiffReport)
async def get_document_chunk_diff(
    document_id: str,
    left_version_id: str = Query(...),
    right_version_id: str = Query(...),
) -> ChunkDiffReport:
    state = get_state()
    if state.file_store.get_document(document_id) is None and state.file_store.get_deleted_document(document_id) is None:
        raise HTTPException(status_code=404, detail="document not found")
    try:
        return state.file_store.chunk_diff(document_id, left_version_id, right_version_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="index version not found")


@router.get("/{document_id}/chunks", response_model=list[DocumentChunk])
async def get_document_chunks(document_id: str) -> list[DocumentChunk]:
    if get_state().file_store.get_document(document_id) is None:
        raise HTTPException(status_code=404, detail="document not found")
    return get_state().file_store.get_chunks(document_id)
