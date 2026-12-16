from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.app.core.time import utc_now
from backend.app.schemas.context import (
    ContextBudget,
    ContextConflict,
    ContextPacket,
    ContextPacketCompareResult,
    ContextPlan,
    ContextQualityReport,
    ContextSource,
    ContextSourceType,
    ContextStrategy,
    ContextTrace,
)
from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.rag import Citation, RetrievedChunk
from backend.app.schemas.record import Record
from backend.app.schemas.run import LoopRun
from backend.app.schemas.world import WorldStateSnapshot


_RECORD_SOURCES = {"record", "evidence_record", "decision_record", "failure_record", "eval_result"}


class ContextEngine:
    """Rule-based local Context Engine for Phase 9."""

    def register_packet(self, packet: ContextPacket) -> ContextPacket:
        return packet

    def create_plan(
        self,
        goal_id: Optional[str] = None,
        run_id: Optional[str] = None,
        phase: str = "act",
        intent: str = "",
        strategy: ContextStrategy = "evidence_first",
        budget: Optional[ContextBudget] = None,
        sources_requested: Optional[List[ContextSourceType]] = None,
        required_source_types: Optional[List[ContextSourceType]] = None,
        quality_constraints: Optional[Dict[str, Any]] = None,
    ) -> ContextPlan:
        return ContextPlan(
            goal_id=goal_id,
            run_id=run_id,
            phase=phase,
            intent=intent,
            strategy=strategy,
            budget=budget or ContextBudget(),
            sources_requested=sources_requested or [],
            required_source_types=required_source_types or [],
            quality_constraints=quality_constraints or {},
        )

    def build_packet(
        self,
        plan: ContextPlan,
        candidate_sources: Sequence[ContextSource],
        final_context: str = "",
        world_snapshot_id: Optional[str] = None,
        *,
        runtime: bool = False,
    ) -> ContextPacket:
        selected, warnings, conflicts = self._select_sources(plan, candidate_sources, runtime=runtime)
        if runtime:
            # Only primary text is model input. Audit records and tool results
            # must never turn into substitute evidence on an empty retrieval.
            chunks = (source for source in selected if source.source_type == "document_chunk")
            # Repeat the chunk identifier on every line so the model does not
            # have to guess which chunk owns a quote deep in a long passage.
            rendered_context = "\n\n".join(
                "\n".join(f"[{index}] {line}" for line in source.content["text"].splitlines())
                for index, source in enumerate(chunks, 1)
            )
        else:
            rendered_context = final_context or self._render_context(selected)
        token_cost = sum(source.token_estimate for source in selected)
        plan.sources = list(selected)
        plan.budget.estimated_tokens = token_cost
        return ContextPacket(
            context_plan_id=plan.context_plan_id,
            goal_id=plan.goal_id,
            run_id=plan.run_id,
            phase=plan.phase,
            plan=plan,
            sources=list(selected),
            content={
                "strategy": plan.strategy,
                "warnings": warnings,
                "conflicts": [conflict.model_dump(mode="json") for conflict in conflicts],
            },
            token_estimate=token_cost,
            final_context=rendered_context,
            trace=ContextTrace(
                selected_source_ids=[source.source_id for source in selected],
                reasons=[source.reason for source in selected],
                conflicts=[conflict.reason for conflict in conflicts],
                warnings=warnings,
                token_cost=token_cost,
            ),
            world_snapshot_id=world_snapshot_id,
        )

    def create_runtime_plan(self, run: LoopRun, goal: GoalSpec) -> ContextPlan:
        return self.create_plan(
            run_id=run.run_id,
            goal_id=goal.goal_id,
            phase="act",
            intent=goal.raw_goal,
            strategy="failure_recovery" if run.iteration > 1 else "evidence_first",
            sources_requested=[
                "document_chunk", "citation", "tool_output", "record", "world_state_snapshot",
                "evidence_record", "decision_record", "failure_record", "eval_result",
            ],
            required_source_types=["document_chunk"] if goal.constraints.requires_evidence else [],
            quality_constraints={"local_first": True, "requires_evidence": goal.constraints.requires_evidence},
        )

    @staticmethod
    def _chunk_tokens(item: RetrievedChunk) -> int:
        base = item.chunk.token_count if item.chunk.token_count > 0 else max(1, len(item.chunk.text) // 4)
        return base + 3 * item.chunk.text.count("\n")

    def select_runtime_chunks(
        self,
        plan: ContextPlan,
        chunks: Sequence[RetrievedChunk],
        *,
        reserved_sources: int = 2,
    ) -> List[RetrievedChunk]:
        """Keep retrieval order and reserve provenance slots for search and snapshot."""
        budget = plan.budget
        limit = min(budget.max_chunks, budget.max_sources - reserved_sources)
        remaining = budget.max_tokens
        selected: List[RetrievedChunk] = []
        for item in chunks:
            if len(selected) >= limit:
                break
            tokens = self._chunk_tokens(item)
            if not item.chunk.text.strip() or tokens > remaining:
                continue
            selected.append(item)
            remaining -= tokens
        return selected

    def build_runtime_packet(
        self,
        run: LoopRun,
        goal: GoalSpec,
        chunks: List[RetrievedChunk],
        citations: List[Citation],
        final_context: str,
        tool_invocation_id: Optional[str],
        records: List[Record],
        depends_on: List[str],
        world_snapshot: Optional[WorldStateSnapshot],
        strategy: Optional[ContextStrategy] = None,
        plan: Optional[ContextPlan] = None,
    ) -> ContextPacket:
        # final_context is kept for earlier callers. Runtime text is always
        # rendered from the very same selected chunks used for citations.
        plan = plan or self.create_runtime_plan(run, goal)
        if plan.run_id not in (None, run.run_id) or plan.goal_id not in (None, goal.goal_id):
            raise ValueError("context plan belongs to another run or goal")
        plan.run_id, plan.goal_id = run.run_id, goal.goal_id
        if strategy is not None:
            plan.strategy = strategy
        reserved = int(bool(tool_invocation_id)) + int(world_snapshot is not None)
        if plan.budget.max_sources < reserved:
            raise ValueError("context source budget cannot fit required tool and snapshot references")
        chunks = self.select_runtime_chunks(plan, chunks, reserved_sources=reserved)
        selected_ids = {item.chunk.chunk_id for item in chunks}
        candidate_sources = self.runtime_sources(
            chunks=chunks,
            citations=[citation for citation in citations if citation.chunk_id in selected_ids],
            tool_invocation_id=tool_invocation_id,
            records=records,
            depends_on=depends_on,
            world_snapshot=world_snapshot,
        )
        packet = self.build_packet(
            plan=plan,
            candidate_sources=candidate_sources,
            world_snapshot_id=world_snapshot.snapshot_id if world_snapshot else None,
            runtime=True,
        )
        packet.content["final_context"] = packet.final_context
        packet.workspace_id = run.workspace_id
        packet.project_id = run.project_id
        packet.created_by_user_id = run.created_by_user_id
        return packet

    def runtime_sources(
        self,
        chunks: List[RetrievedChunk],
        citations: List[Citation],
        tool_invocation_id: Optional[str],
        records: List[Record],
        depends_on: List[str],
        world_snapshot: Optional[WorldStateSnapshot],
    ) -> List[ContextSource]:
        sources: List[ContextSource] = []
        for item in chunks:
            sources.append(
                ContextSource(
                    source_type="document_chunk",
                    ref_id=item.chunk.chunk_id,
                    required=True,
                    reason="retrieved for current goal query",
                    evidence_level="retrieved",
                    verified=True,
                    token_estimate=self._chunk_tokens(item),
                    content=item.chunk.model_dump(mode="json"),
                )
            )
        for citation in citations:
            sources.append(
                ContextSource(
                    source_type="citation",
                    ref_id=citation.citation_id,
                    required=False,
                    reason="citation built from retrieved chunk",
                    evidence_level="citation",
                    verified=True,
                    token_estimate=max(1, len(citation.snippet) // 4),
                    content=citation.model_dump(mode="json"),
                )
            )
        if tool_invocation_id:
            sources.append(
                ContextSource(
                    source_type="tool_output",
                    ref_id=tool_invocation_id,
                    required=True,
                    reason="internal search_knowledge tool output",
                    verified=True,
                    content={"tool_invocation_id": tool_invocation_id},
                )
            )
        for record in records:
            if record.record_id not in depends_on and record.record_type not in {"failure", "verification", "evidence", "decision"}:
                continue
            source_type: ContextSourceType = "record"
            if record.record_type == "failure":
                source_type = "failure_record"
            elif record.record_type == "verification":
                source_type = "eval_result" if "eval_result" in record.content else "record"
            elif record.record_type == "evidence":
                source_type = "evidence_record"
            elif record.record_type == "decision":
                source_type = "decision_record"
            sources.append(
                ContextSource(
                    source_type=source_type,
                    ref_id=record.record_id,
                    required=False,
                    reason="record dependency or recovery signal for current context packet",
                    evidence_level=record.record_type,
                    freshness="current_run",
                    verified=record.record_type in {"evidence", "verification"},
                    token_estimate=max(1, len(str(record.content)) // 4),
                    content=record.model_dump(mode="json"),
                )
            )
        if world_snapshot is not None:
            sources.append(
                ContextSource(
                    source_type="world_state_snapshot",
                    ref_id=world_snapshot.snapshot_id,
                    required=True,
                    reason="operable world state for this run",
                    verified=True,
                    content=world_snapshot.model_dump(mode="json"),
                )
            )
        return sources

    def quality_report(self, packet: ContextPacket) -> ContextQualityReport:
        source_count = len(packet.sources)
        citation_count = sum(1 for source in packet.sources if source.source_type == "citation")
        evidence_count = sum(
            1
            for source in packet.sources
            if source.source_type in {"citation", "evidence", "evidence_record", "document_chunk"}
        )
        stale_count = sum(1 for source in packet.sources if source.freshness not in {"current", "current_run"})
        conflicts = self.detect_conflicts(packet.sources)
        present_types = {source.source_type for source in packet.sources}
        missing_required = [item for item in packet.plan.required_source_types if item not in present_types]
        warnings = list(packet.trace.warnings)
        if missing_required:
            warnings.append("missing_required_source_types")
        if stale_count:
            warnings.append("stale_sources_present")
        if conflicts:
            warnings.append("context_conflicts_present")
        citation_coverage = round(citation_count / source_count, 4) if source_count else 0.0
        evidence_coverage = round(evidence_count / source_count, 4) if source_count else 0.0
        score = max(0.0, min(1.0, evidence_coverage - (0.1 * stale_count) - (0.2 * len(conflicts)) - (0.15 * len(missing_required))))
        return ContextQualityReport(
            context_packet_id=packet.context_packet_id,
            run_id=packet.run_id,
            goal_id=packet.goal_id,
            token_usage=packet.token_estimate,
            max_tokens=packet.plan.budget.max_tokens,
            source_count=source_count,
            citation_coverage=citation_coverage,
            evidence_coverage=evidence_coverage,
            stale_source_count=stale_count,
            conflicting_source_count=len(conflicts),
            missing_required_source_types=missing_required,
            warnings=warnings,
            score=round(score, 4),
        )

    def compare_packets(self, left: ContextPacket, right: ContextPacket) -> ContextPacketCompareResult:
        left_refs = self._source_ref_set(left.sources)
        right_refs = self._source_ref_set(right.sources)
        left_quality = self.quality_report(left)
        right_quality = self.quality_report(right)
        return ContextPacketCompareResult(
            left_context_packet_id=left.context_packet_id,
            right_context_packet_id=right.context_packet_id,
            shared_source_refs=sorted(left_refs & right_refs),
            added_source_refs=sorted(right_refs - left_refs),
            removed_source_refs=sorted(left_refs - right_refs),
            token_delta=right.token_estimate - left.token_estimate,
            evidence_coverage_delta=round(right_quality.evidence_coverage - left_quality.evidence_coverage, 4),
            conflict_delta=right_quality.conflicting_source_count - left_quality.conflicting_source_count,
            stale_source_delta=right_quality.stale_source_count - left_quality.stale_source_count,
            final_context_changed=left.final_context != right.final_context,
        )

    def detect_conflicts(self, sources: Sequence[ContextSource]) -> List[ContextConflict]:
        conflicts: List[ContextConflict] = []
        claim_state_by_key: Dict[str, Tuple[str, str]] = {}
        for source in sources:
            content = source.content or {}
            metadata = source.metadata or {}
            explicit = metadata.get("conflicts_with") or content.get("conflicts_with")
            if explicit:
                conflicts.append(
                    ContextConflict(
                        source_ids=[source.source_id] + [str(item) for item in explicit],
                        reason="explicit_conflict_marker",
                        severity="high",
                    )
                )
            claim_key = str(content.get("claim_id") or metadata.get("claim_id") or "")
            status = str(content.get("status") or metadata.get("status") or "")
            if claim_key and status:
                previous = claim_state_by_key.get(claim_key)
                if previous is not None and previous[0] != status:
                    conflicts.append(
                        ContextConflict(
                            source_ids=[previous[1], source.source_id],
                            reason="claim_status_conflict:%s" % claim_key,
                            severity="medium",
                        )
                    )
                claim_state_by_key[claim_key] = (status, source.source_id)
        return conflicts

    def _select_sources(
        self,
        plan: ContextPlan,
        candidate_sources: Sequence[ContextSource],
        *,
        runtime: bool = False,
    ) -> Tuple[List[ContextSource], List[str], List[ContextConflict]]:
        def priority(source: ContextSource) -> Tuple[int, int, str]:
            # Runtime chunks were budgeted before citation construction. Keep
            # their order and provenance ahead of optional records and snippets.
            if runtime and source.required:
                return (-1, 0, "")
            return self._priority(plan.strategy, source)

        ordered = sorted(candidate_sources, key=priority)
        selected: List[ContextSource] = []
        warnings: List[str] = []
        token_total = 0
        record_total = 0
        required_types = set(plan.required_source_types)
        required_selected = set()
        max_sources = plan.budget.max_sources if runtime else max(1, plan.budget.max_sources)
        for source in ordered:
            required = source.required or (not runtime and source.source_type in required_types)
            would_exceed_sources = len(selected) >= max_sources
            would_exceed_tokens = token_total + source.token_estimate > plan.budget.max_tokens
            is_record = source.source_type in _RECORD_SOURCES
            would_exceed_records = runtime and is_record and record_total >= plan.budget.max_records
            if not required and (would_exceed_sources or would_exceed_tokens or would_exceed_records):
                warnings.append("source_skipped_by_budget:%s:%s" % (source.source_type, source.ref_id))
                continue
            selected.append(source)
            required_selected.add(source.source_type)
            token_total += source.token_estimate
            record_total += int(is_record)
        for required_type in sorted(required_types):
            if required_type not in required_selected:
                warnings.append("missing_required_source_type:%s" % required_type)
        conflicts = self.detect_conflicts(selected)
        if len(conflicts) > plan.budget.max_conflicts:
            warnings.append("context_conflict_budget_exceeded")
        return selected, warnings, conflicts

    def _priority(self, strategy: ContextStrategy, source: ContextSource) -> Tuple[int, int, str]:
        priority_maps = {
            "evidence_first": {
                "citation": 0,
                "evidence": 1,
                "evidence_record": 2,
                "document_chunk": 3,
                "eval_result": 4,
                "decision_record": 5,
                "record": 6,
                "tool_output": 7,
                "world_state_snapshot": 8,
            },
            "failure_recovery": {
                "failure_record": 0,
                "eval_result": 1,
                "citation": 2,
                "evidence_record": 3,
                "document_chunk": 4,
                "decision_record": 5,
                "record": 6,
                "tool_output": 7,
                "world_state_snapshot": 8,
            },
        }
        if strategy == "token_budget":
            return (0 if source.required else 1, source.token_estimate, source.ref_id)
        if strategy == "recency_first":
            freshness_rank = 0 if source.freshness in {"current", "current_run"} else 1
            created = str(source.metadata.get("created_at") or source.content.get("created_at") or utc_now().isoformat())
            return (freshness_rank, -len(created), source.ref_id)
        return (priority_maps.get(strategy, {}).get(source.source_type, 50), source.token_estimate, source.ref_id)

    def _render_context(self, sources: Iterable[ContextSource]) -> str:
        parts = []
        for source in sources:
            text = source.content.get("text") or source.content.get("quote") or source.content.get("snippet") or str(source.content)[:500]
            parts.append("[%s:%s] %s" % (source.source_type, source.ref_id, text))
        return "\n\n".join(parts)

    def _source_ref_set(self, sources: Sequence[ContextSource]) -> set:
        return {"%s:%s" % (source.source_type, source.ref_id) for source in sources}
