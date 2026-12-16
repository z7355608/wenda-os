from backend.app.schemas.evaluation import EvaluationResult


class RegressionEvaluator:
    def compare(self, baseline: str, candidate: str) -> EvaluationResult:
        if baseline.strip() and not candidate.strip():
            return EvaluationResult(
                passed=False,
                score=0.0,
                reasons=["candidate_empty"],
                risk_flags=["regression"],
            )
        return EvaluationResult(passed=True, score=1.0)
