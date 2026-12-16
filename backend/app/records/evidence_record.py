from typing import Any, Dict, List

from backend.app.schemas.rag import Citation
from backend.app.schemas.record import RecordCreateRequest, SourceRef
from backend.app.schemas.world import Claim, Evidence
from backend.app.storage.world_store import WorldStore


def capture_citations(world: WorldStore, run_id: str, goal_id: str, citations: List[Citation]) -> List[Evidence]:
    """Keep retrieval evidence even if generation or verification later fails."""
    items = []
    for citation in citations:
        chunk = world.get_entity_by_external("chunk", citation.chunk_id)
        item = Evidence(
            run_id=run_id, goal_id=goal_id, evidence_type="citation",
            source_chunk_id=citation.chunk_id, source_ref=citation.chunk_id,
            source_entity_id=chunk.entity_id if chunk else None,
            quote=citation.snippet, relevance_score=citation.score, confidence=citation.score,
            metadata={"citation_id": citation.citation_id},
            content={"citation": citation.model_dump(mode="json")},
            source_refs=[SourceRef(document_id=citation.document_id, chunk_id=citation.chunk_id, title=citation.title)],
        )
        world.add_evidence(item)
        world.add_relation_by_external("references_source", "evidence", item.evidence_id, "chunk", citation.chunk_id)
        items.append(item)
    return items


def link_claim(world: WorldStore, text: str, item: Evidence, record_id: str, score: float) -> Claim:
    return link_sources(world, text, [item], record_id, score)


def link_sources(world: WorldStore, text: str, items: List[Evidence], record_id: str, score: float) -> Claim:
    ids = [item.evidence_id for item in items]
    claim = Claim(
        run_id=items[0].run_id, goal_id=items[0].goal_id, claim_type="answer", text=text,
        status="supported", source_record_ids=[record_id], confidence=score,
        supported_by=ids, supports=ids,
    )
    world.add_claim(claim)
    # Keep the legacy first-claim reference. Distinct excerpts can share one source.
    for item in items:
        item.claim_id = item.claim_id or claim.claim_id
        item.metadata.setdefault("claim_ids", []).append(claim.claim_id)
        item.grounding_score = score
        world.add_evidence(item)
        world.add_relation_by_external("supported_by", "claim", claim.claim_id, "evidence", item.evidence_id)
    return claim


def evidence_record(
    run_id: str,
    goal_id: str,
    content: Dict[str, Any],
    source_refs: List[SourceRef],
    depends_on: List[str] = None,
    supports: List[str] = None,
    world_entity_refs: List[str] = None,
) -> RecordCreateRequest:
    return RecordCreateRequest(
        run_id=run_id,
        goal_id=goal_id,
        record_type="evidence",
        phase="record",
        depends_on=depends_on or [],
        created_by="agent",
        visibility="internal",
        content=content,
        source_refs=source_refs,
        supports=supports or [],
        world_entity_refs=world_entity_refs or [],
    )
