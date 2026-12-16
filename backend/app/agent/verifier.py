from backend.app.evals.evaluator import Evaluator
from backend.app.schemas.evaluation import EvaluationResult
from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.rag import GroundingResult


class Verifier:
    def __init__(self) -> None:
        self.evaluator = Evaluator()

    def verify(
        self,
        goal: GoalSpec,
        answer: str,
        grounding: GroundingResult,
    ) -> EvaluationResult:
        return self.evaluator.evaluate_answer(goal, answer, grounding)
