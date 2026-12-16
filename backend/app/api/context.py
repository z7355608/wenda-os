from typing import List

from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.context.context_engine import ContextEngine
from backend.app.schemas.context import (
    ContextBuildRequest,
    ContextPacket,
    ContextPacketCompareRequest,
    ContextPacketCompareResult,
    ContextPlan,
    ContextPlanCreateRequest,
    ContextQualityReport,
    ContextSource,
)

router = APIRouter(prefix="/api/context", tags=["context"])


class RunContext(ContextPacket):
    plans: List[ContextPlan]
    packets: List[ContextPacket]
    trace_metadata: dict


@router.get("/runs/{run_id}", response_model=RunContext)
async def get_context_packet(run_id: str) -> RunContext:
    state = get_state()
    trace = state.get_trace(run_id)
    packet = (state.context_store.get_packet(trace.context_packet_id) if trace and trace.context_packet_id
              else state.get_context_packet_for_run(run_id))
    if packet is None:
        raise HTTPException(status_code=404, detail="context packet not found")
    packets = state.context_store.list_packets_by_run(run_id)
    return RunContext(**packet.model_dump(), plans=[item.plan for item in packets], packets=packets,
                      trace_metadata=trace.metadata if trace else {})


@router.get("/runs/{run_id}/packets", response_model=list[ContextPacket])
async def list_context_packets_for_run(run_id: str) -> list[ContextPacket]:
    if get_state().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return get_state().context_store.list_packets_by_run(run_id)


@router.get("/packets/{context_packet_id}", response_model=ContextPacket)
async def get_context_packet_by_id(context_packet_id: str) -> ContextPacket:
    packet = get_state().context_store.get_packet(context_packet_id)
    if packet is None:
        raise HTTPException(status_code=404, detail="context packet not found")
    return packet


@router.post("/plans", response_model=ContextPlan)
async def create_context_plan(request: ContextPlanCreateRequest) -> ContextPlan:
    plan = ContextEngine().create_plan(
        goal_id=request.goal_id,
        run_id=request.run_id,
        phase=request.phase,
        intent=request.intent,
        strategy=request.strategy,
        budget=request.budget,
        sources_requested=request.sources_requested,
        required_source_types=request.required_source_types,
        quality_constraints=request.quality_constraints,
    )
    return get_state().add_context_plan(plan)


@router.post("/plans/{context_plan_id}/build", response_model=ContextPacket)
async def build_context_packet(context_plan_id: str, request: ContextBuildRequest = ContextBuildRequest()) -> ContextPacket:
    state = get_state()
    plan = state.get_context_plan(context_plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="context plan not found")
    sources = _candidate_sources_for_plan(plan, request.source_refs)
    snapshot_id = None
    if plan.run_id:
        snapshot = state.world_store.create_snapshot(
            plan.run_id,
            goal_id=plan.goal_id,
            summary="Context build snapshot for %s" % context_plan_id,
        )
        state.add_world_snapshot(snapshot)
        snapshot_id = snapshot.snapshot_id
        sources.append(
            ContextSource(
                source_type="world_state_snapshot",
                ref_id=snapshot.snapshot_id,
                reason="world snapshot for explicit context build",
                verified=True,
                content=snapshot.model_dump(mode="json"),
            )
        )
    packet = ContextEngine().build_packet(
        plan=plan,
        candidate_sources=sources,
        final_context=request.final_context,
        world_snapshot_id=snapshot_id,
    )
    return state.add_context_packet(packet)


@router.post("/packets/compare", response_model=ContextPacketCompareResult)
async def compare_context_packets(request: ContextPacketCompareRequest) -> ContextPacketCompareResult:
    state = get_state()
    left = state.context_store.get_packet(request.left_context_packet_id)
    right = state.context_store.get_packet(request.right_context_packet_id)
    if left is None or right is None:
        raise HTTPException(status_code=404, detail="context packet not found")
    return ContextEngine().compare_packets(left, right)


@router.get("/runs/{run_id}/quality", response_model=ContextQualityReport)
async def get_run_context_quality(run_id: str) -> ContextQualityReport:
    packet = get_state().get_context_packet_for_run(run_id)
    if packet is None:
        raise HTTPException(status_code=404, detail="context packet not found")
    return ContextEngine().quality_report(packet)


def _candidate_sources_for_plan(plan: ContextPlan, source_refs: List[str]) -> List[ContextSource]:
    state = get_state()
    refs = set(source_refs)
    sources: List[ContextSource] = []
    if plan.run_id:
        for record in state.record_store.list_by_run(plan.run_id):
            source_type = "record"
            if record.record_type == "failure":
                source_type = "failure_record"
            elif record.record_type == "evidence":
                source_type = "evidence_record"
            elif record.record_type == "decision":
                source_type = "decision_record"
            elif record.record_type == "verification":
                source_type = "eval_result" if "eval_result" in record.content else "record"
            if refs and record.record_id not in refs:
                continue
            sources.append(
                ContextSource(
                    source_type=source_type,
                    ref_id=record.record_id,
                    required=source_type in plan.required_source_types,
                    reason="record selected for explicit context plan",
                    evidence_level=record.record_type,
                    verified=record.record_type in {"verification", "evidence"},
                    token_estimate=max(1, len(str(record.content)) // 4),
                    content=record.model_dump(mode="json"),
                )
            )
    wants_chunks = not plan.sources_requested or "document_chunk" in plan.sources_requested
    if wants_chunks:
        for document in state.file_store.list_documents():
            for chunk in state.file_store.get_chunks(document.document_id):
                if refs and chunk.chunk_id not in refs:
                    continue
                sources.append(
                    ContextSource(
                        source_type="document_chunk",
                        ref_id=chunk.chunk_id,
                        required="document_chunk" in plan.required_source_types,
                        reason="document chunk selected for explicit context plan",
                        evidence_level="retrieved",
                        verified=True,
                        token_estimate=chunk.token_count,
                        content=chunk.model_dump(mode="json"),
                    )
                )
    return sources
