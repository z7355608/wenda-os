from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.knowledge.knowledge_health import KnowledgeHealthChecker
from backend.app.knowledge.retrieval_quality import RetrievalQualityReporter
from backend.app.core.time import utc_now
from backend.app.schemas.run import LoopRun
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.document import Document
from backend.app.schemas.knowledge_base import (
    IndexCompactionResult,
    KnowledgeBase,
    KnowledgeBaseCreateRequest,
    KnowledgeBaseHealthReport,
    KnowledgeBaseIndexStatus,
    RetrievalEvalCase,
    RetrievalEvalRun,
    RetrievalQualityReport,
    RetrievalQualityRequest,
)

router = APIRouter(prefix="/api/knowledge-bases", tags=["knowledge-bases"])


@router.post("", response_model=KnowledgeBase)
async def create_knowledge_base(request: KnowledgeBaseCreateRequest) -> KnowledgeBase:
    state = get_state()
    knowledge_base = KnowledgeBase(
        name=request.name,
        description=request.description,
        metadata=request.metadata,
    )
    created = state.file_store.add_knowledge_base(knowledge_base)
    state.register_knowledge_base(created)
    return created


@router.get("", response_model=list[KnowledgeBase])
async def list_knowledge_bases() -> list[KnowledgeBase]:
    return get_state().file_store.list_knowledge_bases()


@router.get("/{knowledge_base_id}/documents", response_model=list[Document])
async def list_knowledge_base_documents(knowledge_base_id: str) -> list[Document]:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return state.file_store.list_documents(knowledge_base_id)


@router.get("/{knowledge_base_id}/health", response_model=KnowledgeBaseHealthReport)
async def get_knowledge_base_health(knowledge_base_id: str) -> KnowledgeBaseHealthReport:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return KnowledgeHealthChecker(state.file_store).check(knowledge_base_id)


@router.post("/{knowledge_base_id}/retrieval-report", response_model=RetrievalQualityReport)
async def get_retrieval_quality_report(
    knowledge_base_id: str,
    request: RetrievalQualityRequest,
) -> RetrievalQualityReport:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return RetrievalQualityReporter(state.file_store, state.vector_store).report(knowledge_base_id, request)


@router.get("/{knowledge_base_id}/vector-adapters")
async def get_vector_adapter_status(knowledge_base_id: str) -> dict:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return {
        "knowledge_base_id": knowledge_base_id,
        "adapters": state.vector_store.adapter_status(),
        "default_retrieval_type": "hybrid",
    }


@router.get("/{knowledge_base_id}/index-status", response_model=KnowledgeBaseIndexStatus)
async def get_knowledge_base_index_status(knowledge_base_id: str) -> KnowledgeBaseIndexStatus:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    documents = state.file_store.list_documents(knowledge_base_id)
    active_versions = [state.file_store.get_active_index_version(document.document_id) for document in documents]
    stale_document_ids = [
        document.document_id for document, version in zip(documents, active_versions)
        if version is None or document.metadata.get("content_hash") != version.content_hash
    ]
    active_chunks = sum(len(state.file_store.get_chunks(document.document_id)) for document in documents)
    vector_records = sum(len(state.file_store.list_vector_index_records(document.document_id, active_only=True)) for document in documents)
    warnings = []
    if stale_document_ids:
        warnings.append("stale_indexes")
    return KnowledgeBaseIndexStatus(
        knowledge_base_id=knowledge_base_id,
        document_count=len(documents),
        active_index_version_count=sum(1 for version in active_versions if version is not None),
        active_chunk_count=active_chunks,
        inactive_chunk_count=sum(
            len([entry for entry in state.file_store.list_chunk_index_entries(document.document_id) if entry.status == "inactive"])
            for document in documents
        ),
        vector_record_count=vector_records,
        stale_document_ids=stale_document_ids,
        warnings=warnings,
    )


@router.post("/{knowledge_base_id}/index/compact", response_model=IndexCompactionResult)
async def compact_knowledge_base_index(knowledge_base_id: str) -> IndexCompactionResult:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    removed_chunks, removed_entries, removed_vectors, tombstones = state.file_store.compact_knowledge_base(knowledge_base_id)
    return IndexCompactionResult(
        knowledge_base_id=knowledge_base_id,
        compacted=True,
        removed_chunk_count=removed_chunks,
        removed_index_entry_count=removed_entries,
        removed_vector_record_count=removed_vectors,
        preserved_tombstone_count=tombstones,
    )


@router.post("/{knowledge_base_id}/retrieval-evals", response_model=RetrievalEvalRun)
async def run_retrieval_eval(knowledge_base_id: str, request: RetrievalEvalCase) -> RetrievalEvalRun:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    report = RetrievalQualityReporter(state.file_store, state.vector_store).report(
        knowledge_base_id,
        RetrievalQualityRequest(
            query=request.query,
            top_k=request.top_k,
            retrieval_type="hybrid",
            expected_chunk_ids=request.expected_chunk_ids,
        ),
    )
    recall_ok = report.recall_at_k is None or report.recall_at_k >= request.min_recall_at_k
    coverage_ok = report.citation_coverage >= request.min_citation_coverage
    passed = recall_ok and coverage_ok
    run = state.add_run(
        LoopRun(
            goal_id="goal_retrieval_eval",
            status="completed" if passed else "failed",
            final_answer="Retrieval eval passed." if passed else "Retrieval eval failed.",
            metadata={"source": "retrieval_eval", "knowledge_base_id": knowledge_base_id},
            updated_at=utc_now(),
        )
    )
    record = state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=run.goal_id,
            record_type="verification" if passed else "failure",
            phase="verify",
            created_by="system",
            visibility="internal",
            content={"eval_case": request.model_dump(mode="json"), "report": report.model_dump(mode="json"), "passed": passed},
        )
    )
    eval_run = RetrievalEvalRun(
        knowledge_base_id=knowledge_base_id,
        eval_case=request,
        report=report,
        passed=passed,
        record_id=record.record_id,
        run_id=run.run_id,
    )
    state.persistent_store.save_model("retrieval_eval_run", eval_run.eval_run_id, eval_run, status="passed" if passed else "failed")
    eval_entity = state.world_store.register_entity(
        "retrieval_eval_run",
        eval_run.eval_run_id,
        request.name,
        state="passed" if passed else "failed",
        metadata=eval_run.model_dump(mode="json"),
    )
    kb_entity = state.world_store.get_entity_by_external("knowledge_base", knowledge_base_id)
    if kb_entity is not None:
        state.world_store.add_relation("evaluates", eval_entity.entity_id, kb_entity.entity_id)
    return eval_run


@router.get("/{knowledge_base_id}/retrieval-evals", response_model=list[RetrievalEvalRun])
async def list_retrieval_evals(knowledge_base_id: str) -> list[RetrievalEvalRun]:
    state = get_state()
    if state.file_store.get_knowledge_base(knowledge_base_id) is None:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return [
        RetrievalEvalRun.model_validate(payload)
        for payload in state.persistent_store.list_payloads("retrieval_eval_run")
        if payload.get("knowledge_base_id") == knowledge_base_id
    ]


@router.get("/{knowledge_base_id}/retrieval-evals/{eval_run_id}", response_model=RetrievalEvalRun)
async def get_retrieval_eval(knowledge_base_id: str, eval_run_id: str) -> RetrievalEvalRun:
    state = get_state()
    payload = state.persistent_store.get_payload("retrieval_eval_run", eval_run_id)
    if payload is None or payload.get("knowledge_base_id") != knowledge_base_id:
        raise HTTPException(status_code=404, detail="retrieval eval run not found")
    return RetrievalEvalRun.model_validate(payload)
