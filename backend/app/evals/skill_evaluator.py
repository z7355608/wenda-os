from typing import Iterable, List

from backend.app.schemas.evaluation import EvaluationResult
from backend.app.schemas.skill import SkillPackage
from backend.app.schemas.tool import ToolCard
from backend.app.storage.db import AppState


class SkillEvaluator:
    """Rule-based Phase 4 evaluator for SkillPackage trustworthiness."""

    def __init__(self, state: AppState) -> None:
        self.state = state

    def evaluate(self, skill: SkillPackage, eval_case_ids: Iterable[str] = ()) -> EvaluationResult:
        reasons: List[str] = []
        risk_flags: List[str] = []
        suggestions: List[str] = []

        if not skill.steps:
            reasons.append("skill has no derived steps")
        if not skill.required_context:
            reasons.append("skill has no required context sources")
        if not skill.eval_cases:
            reasons.append("skill has no eval cases")
        if not skill.source_evidence_ids:
            reasons.append("skill has no evidence provenance")
        if not skill.source_claim_ids:
            reasons.append("skill has no claim provenance")
        if not skill.source_record_ids:
            reasons.append("skill has no record provenance")

        for run_id in skill.source_run_ids or skill.created_from_runs:
            run = self.state.get_run(run_id)
            if run is None:
                reasons.append("source run not found: %s" % run_id)
            elif run.status != "completed":
                reasons.append("source run is not completed: %s" % run_id)

        if skill.required_context:
            context_backed = False
            for run_id in skill.source_run_ids or skill.created_from_runs:
                if self.state.get_context_packet_for_run(run_id) is not None:
                    context_backed = True
                    break
            if not context_backed:
                reasons.append("required context is not backed by a ContextPacket")

        verification_records = []
        for run_id in skill.source_run_ids or skill.created_from_runs:
            verification_records.extend(
                record for record in self.state.record_store.list_by_run(run_id)
                if record.record_type == "verification"
            )
        if not verification_records:
            reasons.append("source runs have no verification records")

        eval_case_id_set = set(eval_case_ids or skill.eval_cases)
        known_eval_cases = {case.eval_case_id for case in self.state.eval_cases}
        missing_eval_cases = sorted(eval_case_id_set - known_eval_cases)
        if missing_eval_cases:
            reasons.append("unknown eval cases: %s" % ", ".join(missing_eval_cases))

        dangerous_tools = self._unsafe_required_tools(skill.required_tools)
        if dangerous_tools:
            risk_flags.extend("unsafe required tool: %s" % tool_name for tool_name in dangerous_tools)

        missing_tools = sorted(tool_name for tool_name in skill.required_tools if tool_name not in self.state.tool_specs)
        if missing_tools:
            risk_flags.extend("missing required tool: %s" % tool_name for tool_name in missing_tools)

        score = 1.0
        score -= min(0.7, 0.1 * len(reasons))
        score -= min(0.4, 0.12 * len(risk_flags))
        passed = not reasons and not risk_flags and score >= 0.8
        if not passed:
            suggestions.append("review source records, evidence, eval cases, and tool permissions before verifying")

        return EvaluationResult(
            passed=passed,
            score=max(0.0, round(score, 2)),
            reasons=reasons,
            risk_flags=risk_flags,
            suggestions=suggestions,
        )

    def _unsafe_required_tools(self, tool_names: Iterable[str]) -> List[str]:
        unsafe: List[str] = []
        for tool_name in tool_names:
            spec: ToolCard = self.state.tool_specs.get(tool_name)  # type: ignore[assignment]
            if spec is not None and spec.permission_level in {"dangerous", "internal"}:
                unsafe.append(tool_name)
        return sorted(unsafe)
