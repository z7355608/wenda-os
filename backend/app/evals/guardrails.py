from backend.app.schemas.evaluation import EvaluationResult
from backend.app.schemas.tool import ToolSpec


class Guardrails:
    def check_tool_allowed(self, spec: ToolSpec) -> EvaluationResult:
        if spec.permission_level == "dangerous":
            return EvaluationResult(
                passed=False,
                score=0.0,
                reasons=["dangerous_tool_blocked"],
                risk_flags=["tool_permission"],
                suggestions=["require explicit migration and approval before enabling"],
            )
        if spec.requires_human_approval:
            return EvaluationResult(
                passed=False,
                score=0.5,
                reasons=["human_approval_required"],
                risk_flags=["approval_required"],
                suggestions=["wait for human confirmation"],
            )
        return EvaluationResult(passed=True, score=1.0)
