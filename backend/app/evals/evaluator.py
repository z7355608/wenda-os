from typing import List

from backend.app.schemas.evaluation import EvalCase, EvaluationResult
from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.rag import GroundingResult


class Evaluator:
    def evaluate_grounding(
        self, case: EvalCase, answer: str, grounding: GroundingResult, evidence_types: List[str], cost: float,
    ) -> EvaluationResult:
        reasons = list(grounding.reasons)
        if not grounding.passed:
            reasons.append("grounding_failed")
        if grounding.score < case.min_grounding_score:
            reasons.append("grounding_score_below_threshold")
        if grounding.citation_coverage < case.min_citation_coverage:
            reasons.append("citation_coverage_below_threshold")
        if not set(case.expected_evidence).issubset(evidence_types):
            reasons.append("missing_expected_evidence")
        # A matching filename is not an answer. Keep the template's required citations header.
        body, header, _ = answer.partition("\n\nCitations:\n")
        if any(term not in body + header for term in case.must_include):
            reasons.append("missing_required_text")
        if any(term in body for term in case.must_not_include):
            reasons.append("forbidden_text")
        if case.max_cost is not None and cost > case.max_cost:
            reasons.append("max_cost_exceeded")
        return EvaluationResult(passed=not reasons, score=grounding.score, reasons=reasons)

    def evaluate_answer(
        self,
        goal: GoalSpec,
        answer: str,
        grounding: GroundingResult,
    ) -> EvaluationResult:
        reasons: List[str] = []
        suggestions: List[str] = []
        if not answer.strip():
            reasons.append("empty_answer")
            suggestions.append("generate a substantive answer")
        if goal.constraints.requires_evidence and not grounding.passed:
            reasons.append("grounding_failed")
            suggestions.append("collect more evidence before completion")
        covered = self._coverage(goal.success_criteria, answer)
        score = round((grounding.score + covered) / 2, 4)
        passed = not reasons and score >= 0.6
        return EvaluationResult(
            passed=passed,
            score=score,
            reasons=reasons,
            risk_flags=[] if passed else ["quality_below_threshold"],
            suggestions=suggestions,
        )

    def _coverage(self, success_criteria: List[str], answer: str) -> float:
        if not success_criteria:
            return 1.0
        normalized = answer.lower()
        hits = 0
        for criterion in success_criteria:
            tokens = [token.lower() for token in criterion.split() if token.strip()]
            if not tokens:
                hits += 1
            elif any(token in normalized for token in tokens):
                hits += 1
        return hits / len(success_criteria)
